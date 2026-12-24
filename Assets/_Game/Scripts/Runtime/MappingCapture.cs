using System;
using System.Collections.Concurrent;
using System.Globalization;
using System.IO;
using System.Text;
using System.Threading;
using Unity.Collections;
using UnityEngine;
using UnityEngine.Experimental.Rendering;
using UnityEngine.XR.ARFoundation;
using UnityEngine.XR.ARSubsystems;

namespace FriLens
{
    /// <summary>
    /// One mapping pass: snapshots of the camera with ARCore's pose, saved to the phone for
    /// tools/mapping/frilens_map.py (ADR 012, docs/2026-12-12-navrh-domaceho-testu-mapovania.md).
    ///
    /// Every pass is a folder next to the session log, frilens-…-mapN, with the JPEGs,
    /// frames.csv (one row per snapshot) and capture.json (what holds for the whole pass). The
    /// pose stays raw Unity space; converting it for COLMAP is the notebook's job. Encoding and
    /// writing run on a background thread, because a 1080p JPEG takes longer than a frame.
    /// Nothing depends on the cable: the monitor only gets told that a snapshot happened.
    /// </summary>
    public class MappingCapture : MonoBehaviour
    {
        const string FramesHeader =
            "idx,time_s,file,tracking,px,py,pz,qx,qy,qz,qw,fx,fy,cx,cy,w,h,ang_speed_dps";
        const string PosesHeader = "time_s,tracking,px,py,pz,qx,qy,qz,qw";
        const long MinFreeBytes = 1_000_000_000;  // ~3 400 snapshots; the monitor warns at the same mark

        [SerializeField] ARCameraManager m_CameraManager;
        [SerializeField] Transform m_Camera;
        [SerializeField] SessionLogger m_Logger;
        [SerializeField] MonitorLink m_Link;

        [SerializeField] float m_StepMeters = 0.30f;
        [SerializeField] float m_StepDegrees = 10f;
        [SerializeField] float m_MaxDegreesPerSecond = 30f;

        [Tooltip("Najväčšie rozlíšenie obrazu z ARCore, ktoré sa vyberie. Väčšie spomaľuje zápis.")]
        [SerializeField] Vector2Int m_MaxResolution = new(1920, 1080);

        [SerializeField, Range(50, 100)] int m_JpegQuality = 90;

        [Tooltip("Ako sa obraz z ARCore otočí pred uložením. Overiť na prvej snímke z telefónu: "
            + "nesmie byť hore nohami ani zrkadlový.")]
        [SerializeField] XRCpuImage.Transformation m_Transformation = XRCpuImage.Transformation.MirrorX;

        struct Job
        {
            public int Index;
            public string Row;
            public string Question;  // for the notebook, null when it does not want this snapshot
            public byte[] Rgb;
            public int Width, Height;
        }

        readonly MappingTrigger m_Trigger = new();
        BlockingCollection<Job> m_Jobs;
        Thread m_Worker;
        StreamWriter m_Frames;
        StreamWriter m_Poses;
        float m_PoseTime = -1f;  // Time.time of the previous frame: the ARCore frame the transform shows now
        float m_PosesFlushAt;
        bool m_Stopping;  // End() returned, the writer still has snapshots to save
        string m_Folder = "";
        int m_PassCount;
        int m_Busy;
        XRCpuImage m_Pending;
        bool m_HasPending;
        int m_PendingFrame;
        float m_PendingTime;
        float m_PendingSpeed;
        XRCameraIntrinsics m_PendingIntrinsics;
        int m_Saved;
        int m_Failed;
        string m_ConfigurationName;

        public bool IsCapturing { get; private set; }

        /// <summary>Snapshots started in this pass.</summary>
        public int SnapshotCount { get; private set; }

        /// <summary>Snapshots already written to the phone.</summary>
        public int SavedCount => Volatile.Read(ref m_Saved);

        public string FolderPath => m_Folder;

        /// <summary>Snapshots of this pass that were dropped or failed to save.</summary>
        public int FailedCount => Volatile.Read(ref m_Failed);

        /// <summary>Snapshots converted and waiting to be written.</summary>
        public int QueueLength => m_Jobs?.Count ?? 0;

        /// <summary>The pass running or last run, 0 before the first.</summary>
        public int PassNumber => m_PassCount;

        public bool SetCapturing(bool on)
        {
            if (on == IsCapturing)
                return IsCapturing;
            if (on)
                Begin();
            else
                End();
            return IsCapturing;
        }

        void OnDisable()
        {
            SetCapturing(false);
            if (!m_Stopping)
                return;
            // Closing: wait here, a background thread would drop the queue together with the app.
            if (m_Worker.Join(5000))
                FinishStop();
            else
                Mark("map-writer still busy after 5 s");
        }

        void Begin()
        {
            if (m_CameraManager == null || m_Camera == null)
            {
                Mark("map-unavailable; no AR camera");
                return;
            }

            if (m_Stopping)
            {
                Mark($"map-busy; pass {m_PassCount} still writing {QueueLength} snapshots");
                return;
            }

            var free = PhoneStatus.Read().FreeBytes;
            if (free.HasValue && free.Value < MinFreeBytes)
            {
                Mark($"map-unavailable; free {F(free.Value / 1e9f, 1)} GB");
                return;
            }

            m_PassCount++;
            var stem = m_Logger != null && m_Logger.FilePath.Length > 0
                ? Path.GetFileNameWithoutExtension(m_Logger.FilePath)
                : $"frilens-{DateTime.Now:yyyyMMdd-HHmmss}";
            m_Folder = Path.Combine(Application.persistentDataPath, $"{stem}-map{m_PassCount}");

            var configuration = SelectResolution();
            try
            {
                Directory.CreateDirectory(m_Folder);
                m_Frames = new StreamWriter(Path.Combine(m_Folder, "frames.csv"), false,
                    new UTF8Encoding(false));
                m_Frames.WriteLine(FramesHeader);
                m_Poses = new StreamWriter(Path.Combine(m_Folder, "poses.csv"), false,
                    new UTF8Encoding(false));
                m_Poses.WriteLine(PosesHeader);
                File.WriteAllText(Path.Combine(m_Folder, "capture.json"), CaptureInfo(configuration));
            }
            catch (Exception e)
            {
                Mark($"map-failed {e.GetType().Name}: {e.Message}");
                m_Frames?.Dispose();
                m_Frames = null;
                m_Poses?.Dispose();
                m_Poses = null;
                return;
            }

            m_Trigger.StepMeters = m_StepMeters;
            m_Trigger.StepDegrees = m_StepDegrees;
            m_Trigger.MaxDegreesPerSecond = m_MaxDegreesPerSecond;
            m_Trigger.Reset();
            SnapshotCount = 0;
            m_Saved = 0;
            m_Failed = 0;
            m_Busy = 0;
            m_PoseTime = -1f;
            m_PosesFlushAt = Time.time + 1f;

            m_Jobs = new BlockingCollection<Job>(32);
            m_Worker = new Thread(Write) { IsBackground = true, Name = "FriLens map writer" };
            m_Worker.Start();
            IsCapturing = true;
            Mark($"map-start {m_PassCount}; {Path.GetFileName(m_Folder)}; camera {configuration}");
        }

        void End()
        {
            IsCapturing = false;
            if (m_HasPending)
            {
                m_Pending.Dispose();
                m_HasPending = false;
                Interlocked.Increment(ref m_Failed);
                Interlocked.Exchange(ref m_Busy, 0);
            }
            m_Jobs.CompleteAdding();
            m_Poses.Dispose();
            m_Poses = null;
            // The writer closes frames.csv after its last snapshot; LateUpdate logs map-stop then.
            // Waiting here froze AR for up to 5 s at every stop.
            m_Stopping = true;
        }

        void FinishStop()
        {
            m_Stopping = false;
            m_Worker = null;
            Mark($"map-stop {m_PassCount}; saved {SavedCount} of {SnapshotCount}; failed {m_Failed}");
        }

        void LateUpdate()
        {
            if (m_Stopping && !m_Worker.IsAlive)
                FinishStop();
            if (!IsCapturing)
                return;

            var now = Time.time;
            var position = m_Camera.position;
            var rotation = m_Camera.rotation;
            var tracking = ARSession.state == ARSessionState.SessionTracking
                && ARSession.notTrackingReason == NotTrackingReason.None;
            WritePose(position, rotation, tracking, now);

            if (m_HasPending && Time.frameCount > m_PendingFrame)
                FinishPending(position, rotation, tracking);

            if (!m_Trigger.Due(now, position, rotation, tracking))
                return;

            // The previous snapshot is still waiting or converting: stay due, try next frame.
            if (m_HasPending || Interlocked.CompareExchange(ref m_Busy, 1, 0) != 0)
                return;
            if (!m_CameraManager.TryAcquireLatestCpuImage(out var image))
            {
                Interlocked.Exchange(ref m_Busy, 0);
                return;
            }

            // The camera transform read in LateUpdate comes from the input update that ran before
            // ARCore's update this frame, so it is one ARCore frame older than this image (the
            // first home pass: best match at +40 ms, 2.5° → 1.9°). The pose is therefore taken
            // on the next frame, when the transform has caught up with the frame of this image.
            m_CameraManager.TryGetIntrinsics(out m_PendingIntrinsics);
            m_Pending = image;
            m_HasPending = true;
            m_PendingFrame = Time.frameCount;
            m_PendingTime = now;
            m_PendingSpeed = m_Trigger.DegreesPerSecond;
            m_Trigger.Taken(position, rotation);
        }

        void WritePose(Vector3 p, Quaternion q, bool tracking, float now)
        {
            // The transform read now shows the ARCore frame of the previous Unity frame (the same
            // lag the deferred snapshot pose handles), so the row gets that frame's time and
            // poses.csv lines up with frames.csv.
            if (m_PoseTime >= 0f)
                m_Poses.WriteLine(string.Join(",", F(m_PoseTime, 4), tracking ? "1" : "0",
                    F(p.x, 4), F(p.y, 4), F(p.z, 4), F(q.x, 6), F(q.y, 6), F(q.z, 6), F(q.w, 6)));
            m_PoseTime = now;
            if (now >= m_PosesFlushAt)
            {
                m_Poses.Flush();  // a phone in a pocket gets killed without warning
                m_PosesFlushAt = now + 1f;
            }
        }

        void FinishPending(Vector3 position, Quaternion rotation, bool tracking)
        {
            var image = m_Pending;
            m_HasPending = false;
            if (!tracking)
            {
                image.Dispose();
                Interlocked.Increment(ref m_Failed);  // the pose of this frame is not to be trusted
                Interlocked.Exchange(ref m_Busy, 0);
                return;
            }

            var index = SnapshotCount++;
            var now = m_PendingTime;
            var row = Row(index, now, position, rotation, m_PendingIntrinsics, image.width, image.height,
                m_PendingSpeed);

            var question = m_Link != null && m_Link.WantsSnapshot
                ? m_Link.Question(now, position, rotation, m_PendingIntrinsics, m_Transformation)
                : null;

            var jobs = m_Jobs;
            image.ConvertAsync(new XRCpuImage.ConversionParams(image, TextureFormat.RGB24, m_Transformation),
                (status, used, data) =>
                {
                    try
                    {
                        // TryAdd, not Add: this callback runs on the main thread, and a full queue
                        // (the writer behind by 32 JPEGs) must drop a snapshot, not freeze AR.
                        var queued = status == XRCpuImage.AsyncConversionStatus.Ready
                            && !jobs.IsAddingCompleted
                            && jobs.TryAdd(new Job
                            {
                                Index = index, Row = row, Question = question, Rgb = data.ToArray(),
                                Width = used.outputDimensions.x, Height = used.outputDimensions.y
                            });
                        if (!queued)
                            Interlocked.Increment(ref m_Failed);
                    }
                    catch (InvalidOperationException)
                    {
                        Interlocked.Increment(ref m_Failed);  // the pass ended mid-conversion
                    }
                    finally
                    {
                        Interlocked.Exchange(ref m_Busy, 0);
                    }
                });
            image.Dispose();  // safe: the conversion does not depend on the image any more

            if (m_Link != null)
                m_Link.SendSnap(now, position, rotation);
        }

        void Write()
        {
            foreach (var job in m_Jobs.GetConsumingEnumerable())
            {
                try
                {
                    var jpeg = ImageConversion.EncodeArrayToJPG(job.Rgb, GraphicsFormat.R8G8B8_SRGB,
                        (uint)job.Width, (uint)job.Height, 0, m_JpegQuality);
                    File.WriteAllBytes(Path.Combine(m_Folder, $"{job.Index:D5}.jpg"), jpeg);
                    m_Frames.WriteLine(job.Row);
                    m_Frames.Flush();  // a phone in a pocket gets killed without warning
                    Interlocked.Increment(ref m_Saved);
                    if (job.Question != null)
                        m_Link.Ask(job.Question, jpeg);
                }
                catch (Exception e)
                {
                    Interlocked.Increment(ref m_Failed);
                    Debug.LogWarning($"{nameof(MappingCapture)}: snapshot {job.Index} not saved: {e.Message}");
                }
            }
            m_Frames.Dispose();  // after the last snapshot; End() no longer waits for this thread
        }

        string SelectResolution()
        {
            // Once per app run. currentConfiguration reads back null on ARCore, so comparing with it
            // set the configuration again on every map-start; a change restarts the camera and can
            // reset ARCore's origin, which would put map2 in other coordinates than map1 of the same log.
            if (m_ConfigurationName != null)
                return m_ConfigurationName;

            XRCameraConfiguration? best = null;
            try
            {
                using var configurations = m_CameraManager.GetConfigurations(Allocator.Temp);
                foreach (var candidate in configurations)
                {
                    var r = candidate.resolution;
                    if (r.x > m_MaxResolution.x || r.y > m_MaxResolution.y)
                        continue;
                    if (best == null || r.x * r.y > best.Value.resolution.x * best.Value.resolution.y)
                        best = candidate;
                }

                if (best.HasValue && m_CameraManager.currentConfiguration != best)
                    m_CameraManager.currentConfiguration = best;
            }
            catch (Exception e)
            {
                Mark($"map-camera-config {e.GetType().Name}: {e.Message}");
            }

            // currentConfiguration reads back null until ARCore applies the change on a later
            // frame, so the requested one is what gets reported.
            var chosen = best ?? m_CameraManager.currentConfiguration;
            m_ConfigurationName = chosen.HasValue
                ? $"{chosen.Value.resolution.x}x{chosen.Value.resolution.y}"
                : "unknown";
            return m_ConfigurationName;
        }

        string CaptureInfo(string configuration)
        {
            var log = m_Logger != null ? Path.GetFileName(m_Logger.FilePath) : "";
            return "{\n"
                + $"  \"app\": \"{Application.version}\",\n"
                + $"  \"device\": \"{SystemInfo.deviceModel}\",\n"
                + $"  \"log\": \"{log}\",\n"
                + $"  \"screen_orientation\": \"{Screen.orientation}\",\n"
                + $"  \"camera_configuration\": \"{configuration}\",\n"
                + $"  \"transformation\": \"{m_Transformation}\",\n"
                + $"  \"step_m\": {F(m_StepMeters, 2)},\n"
                + $"  \"step_deg\": {F(m_StepDegrees, 1)},\n"
                + $"  \"max_deg_per_s\": {F(m_MaxDegreesPerSecond, 1)},\n"
                + $"  \"jpeg_quality\": {m_JpegQuality}\n"
                + "}\n";
        }

        static string Row(int index, float time, Vector3 p, Quaternion q, XRCameraIntrinsics k,
            int width, int height, float degreesPerSecond)
        {
            return string.Join(",",
                index.ToString(CultureInfo.InvariantCulture), F(time, 3), $"{index:D5}.jpg", "Tracking",
                F(p.x, 4), F(p.y, 4), F(p.z, 4),
                F(q.x, 6), F(q.y, 6), F(q.z, 6), F(q.w, 6),
                F(k.focalLength.x, 2), F(k.focalLength.y, 2), F(k.principalPoint.x, 2), F(k.principalPoint.y, 2),
                width.ToString(CultureInfo.InvariantCulture), height.ToString(CultureInfo.InvariantCulture),
                F(degreesPerSecond, 1));
        }

        static string F(float value, int digits)
            => value.ToString("F" + digits, CultureInfo.InvariantCulture);

        void Mark(string label)
        {
            if (m_Logger != null)
                m_Logger.MarkEvent(label);
            else
                Debug.Log($"{nameof(MappingCapture)}: {label}");
        }
    }
}
