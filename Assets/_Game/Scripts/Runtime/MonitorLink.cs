using System;
using System.Collections.Concurrent;
using System.Globalization;
using System.Net.Sockets;
using System.Text;
using System.Threading;
using UnityEngine;
using UnityEngine.Experimental.Rendering;
using UnityEngine.XR.ARFoundation;
using UnityEngine.XR.ARSubsystems;

namespace FriLens
{
    /// <summary>
    /// Streams the pose, a small camera preview, ARCore's feature points and every mapping
    /// snapshot to frilens_monitor.py on the notebook. The format is tools/mapping/protocol.py.
    ///
    /// The phone connects to its own 127.0.0.1:47800, which `adb reverse` forwards over the USB
    /// cable, so no Wi-Fi is involved and the phone charges meanwhile. Nothing here may slow the
    /// app or lose data: sockets and JPEG encoding live on a background thread, and while nobody
    /// listens no message is even built. Mapping saves its snapshots to the phone regardless;
    /// this is only a view of it.
    /// </summary>
    public class MonitorLink : MonoBehaviour
    {
        public const int Port = 47800;

        [SerializeField] Transform m_Camera;
        [SerializeField] ARCameraManager m_CameraManager;
        [SerializeField] ARPointCloudManager m_PointClouds;
        [SerializeField] SessionLogger m_Logger;
        [SerializeField] MappingCapture m_Capture;

        [SerializeField, Range(1f, 30f)] float m_PosesPerSecond = 10f;
        [SerializeField, Range(0.2f, 10f)] float m_PreviewsPerSecond = 2f;
        [SerializeField, Range(0.2f, 5f)] float m_PointsPerSecond = 1f;
        [SerializeField] int m_MaxPoints = 3000;

        sealed class Message
        {
            public string Kind;
            public string Fields;     // JSON members without braces, e.g. "time":1.234
            public byte[] Blob;
            public byte[] Rgb;        // encoded to JPEG on the sender thread
            public int Width, Height;
        }

        // Bounded: if the cable stalls, new messages are dropped rather than piling up.
        readonly BlockingCollection<Message> m_Outbox = new(256);
        Thread m_Thread;
        volatile bool m_Running;
        volatile bool m_Connected;
        int m_PreviewBusy;

        float m_NextPose, m_NextPreview, m_NextPoints;
        bool m_HasLast;
        float m_LastTime;
        Quaternion m_LastRotation;
        float m_DegreesPerSecond;
        float[] m_PointBuffer;
        float m_NextStat;
        int m_FrameCount;
        float m_FrameWindowStart;
        float m_Fps;

        /// <summary>True while the notebook end of the cable accepts data.</summary>
        public bool Connected => m_Connected;

        void OnEnable()
        {
            m_Running = true;
            m_Thread = new Thread(Run) { IsBackground = true, Name = "FriLens monitor link" };
            m_Thread.Start();
        }

        void OnDisable()
        {
            m_Running = false;
            m_Thread?.Join(1000);
            m_Thread = null;
            m_Connected = false;
        }

        void Update()
        {
            m_FrameCount++;
            if (Time.unscaledTime - m_FrameWindowStart >= 1f)
            {
                m_Fps = m_FrameCount / (Time.unscaledTime - m_FrameWindowStart);
                m_FrameCount = 0;
                m_FrameWindowStart = Time.unscaledTime;
            }

            if (!m_Connected || m_Camera == null)
            {
                m_HasLast = false;
                return;
            }

            var now = Time.time;
            var position = m_Camera.position;
            var rotation = m_Camera.rotation;
            if (m_HasLast && now > m_LastTime)
                m_DegreesPerSecond = Quaternion.Angle(m_LastRotation, rotation) / (now - m_LastTime);
            m_HasLast = true;
            m_LastTime = now;
            m_LastRotation = rotation;

            if (now >= m_NextPose)
            {
                m_NextPose = now + 1f / m_PosesPerSecond;
                var ok = ARSession.state == ARSessionState.SessionTracking
                    && ARSession.notTrackingReason == NotTrackingReason.None;
                var tracking = ok ? "Tracking"
                    : ARSession.state == ARSessionState.SessionTracking ? "Limited"
                    : ARSession.state.ToString();
                Post("pose", TimeField(now) + ",\"p\":" + Vec(position) + ",\"q\":" + Quat(rotation)
                    + ",\"tr\":\"" + tracking + "\",\"why\":\"" + ARSession.notTrackingReason
                    + "\",\"ang\":" + m_DegreesPerSecond.ToString("F1", CultureInfo.InvariantCulture));
            }

            if (now >= m_NextPreview)
            {
                m_NextPreview = now + 1f / m_PreviewsPerSecond;
                SendPreview(now);
            }

            if (now >= m_NextPoints)
            {
                m_NextPoints = now + 1f / m_PointsPerSecond;
                SendPoints(now);
            }

            if (now >= m_NextStat)
            {
                m_NextStat = now + 1f;
                SendStat(now);
            }
        }

        /// <summary>One mapping snapshot, so the monitor can draw coverage.</summary>
        public void SendSnap(float time, Vector3 position, Quaternion rotation)
        {
            if (m_Connected)
                Post("snap", TimeField(time) + ",\"p\":" + Vec(position) + ",\"q\":" + Quat(rotation));
        }

        void SendStat(float now)
        {
            var s = PhoneStatus.Read();
            var b = new StringBuilder(TimeField(now));
            if (m_Logger != null && m_Logger.FilePath.Length > 0)
                b.Append(",\"log\":\"").Append(System.IO.Path.GetFileNameWithoutExtension(m_Logger.FilePath)).Append('"');
            if (s.Battery.HasValue)
                b.Append(",\"bat\":").Append(s.Battery.Value.ToString("F3", CultureInfo.InvariantCulture));
            if (s.Charging.HasValue)
                b.Append(",\"chg\":").Append(s.Charging.Value ? "true" : "false");
            if (s.TemperatureC.HasValue)
                b.Append(",\"temp\":").Append(s.TemperatureC.Value.ToString("F1", CultureInfo.InvariantCulture));
            if (s.Thermal.HasValue)
                b.Append(",\"therm\":").Append(s.Thermal.Value.ToString(CultureInfo.InvariantCulture));
            if (s.FreeBytes.HasValue)
                b.Append(",\"free\":").Append(s.FreeBytes.Value.ToString(CultureInfo.InvariantCulture));
            b.Append(",\"fps\":").Append(m_Fps.ToString("F1", CultureInfo.InvariantCulture));
            if (m_Capture != null)
                b.Append(",\"map\":{\"on\":").Append(m_Capture.IsCapturing ? "true" : "false")
                    .Append(",\"n\":").Append(m_Capture.PassNumber)
                    .Append(",\"saved\":").Append(m_Capture.SavedCount)
                    .Append(",\"failed\":").Append(m_Capture.FailedCount)
                    .Append(",\"queue\":").Append(m_Capture.QueueLength).Append('}');
            Post("stat", b.ToString());
        }

        void SendPreview(float now)
        {
            if (m_CameraManager == null || Interlocked.CompareExchange(ref m_PreviewBusy, 1, 0) != 0)
                return;
            if (!m_CameraManager.TryAcquireLatestCpuImage(out var image))
            {
                Interlocked.Exchange(ref m_PreviewBusy, 0);
                return;
            }

            // About 480 px wide is plenty to see where the camera points.
            var divisor = Mathf.Max(1, Mathf.CeilToInt(image.width / 480f));
            var conversion = new XRCpuImage.ConversionParams(image, TextureFormat.RGB24,
                XRCpuImage.Transformation.MirrorX)
            {
                outputDimensions = new Vector2Int(image.width / divisor, image.height / divisor)
            };
            var fields = TimeField(now);
            image.ConvertAsync(conversion, (status, used, data) =>
            {
                if (status == XRCpuImage.AsyncConversionStatus.Ready)
                {
                    Post(new Message
                    {
                        Kind = "img", Fields = fields, Rgb = data.ToArray(),
                        Width = used.outputDimensions.x, Height = used.outputDimensions.y
                    });
                }
                Interlocked.Exchange(ref m_PreviewBusy, 0);
            });
            image.Dispose();  // safe: the conversion does not depend on the image any more
        }

        void SendPoints(float now)
        {
            if (m_PointClouds == null)
                return;

            m_PointBuffer ??= new float[m_MaxPoints * 3];
            var count = 0;
            foreach (var cloud in m_PointClouds.trackables)
            {
                var positions = cloud.positions;
                if (!positions.HasValue)
                    continue;
                var space = cloud.transform;
                foreach (var local in positions.Value)
                {
                    if (count >= m_MaxPoints)
                        break;
                    var world = space.TransformPoint(local);
                    m_PointBuffer[count * 3] = world.x;
                    m_PointBuffer[count * 3 + 1] = world.y;
                    m_PointBuffer[count * 3 + 2] = world.z;
                    count++;
                }
            }

            if (count == 0)
                return;
            var blob = new byte[count * 12];
            Buffer.BlockCopy(m_PointBuffer, 0, blob, 0, blob.Length);  // little-endian on Android
            Post(new Message { Kind = "points", Fields = TimeField(now), Blob = blob });
        }

        void Post(string kind, string fields) => Post(new Message { Kind = kind, Fields = fields });

        void Post(Message message)
        {
            if (m_Connected)
                m_Outbox.TryAdd(message);
        }

        void Run()
        {
            while (m_Running)
            {
                try
                {
                    using var client = new TcpClient();
                    client.NoDelay = true;
                    client.Connect("127.0.0.1", Port);
                    using var stream = client.GetStream();
                    m_Connected = true;
                    while (m_Running)
                    {
                        if (!m_Outbox.TryTake(out var message, 500))
                            continue;
                        var bytes = Encode(message);
                        stream.Write(bytes, 0, bytes.Length);
                    }
                }
                catch (Exception)
                {
                    // Nobody listens, adb reverse is not set up, or the cable was pulled. Try again.
                }
                finally
                {
                    m_Connected = false;
                }

                while (m_Outbox.TryTake(out _)) { }  // what piled up belongs to a dead connection
                for (var i = 0; i < 20 && m_Running; i++)
                    Thread.Sleep(100);
            }
        }

        static byte[] Encode(Message message)
        {
            var blob = message.Blob;
            if (message.Rgb != null)
                blob = ImageConversion.EncodeArrayToJPG(message.Rgb, GraphicsFormat.R8G8B8_SRGB,
                    (uint)message.Width, (uint)message.Height, 0, 70);

            var header = "{\"t\":\"" + message.Kind + "\"," + message.Fields
                + (blob != null ? ",\"n\":" + blob.Length : "") + "}\n";
            var head = Encoding.UTF8.GetBytes(header);
            if (blob == null)
                return head;
            var bytes = new byte[head.Length + blob.Length];
            Buffer.BlockCopy(head, 0, bytes, 0, head.Length);
            Buffer.BlockCopy(blob, 0, bytes, head.Length, blob.Length);
            return bytes;
        }

        static string TimeField(float time)
            => "\"time\":" + time.ToString("F3", CultureInfo.InvariantCulture);

        static string Vec(Vector3 v) => string.Format(CultureInfo.InvariantCulture,
            "[{0:F4},{1:F4},{2:F4}]", v.x, v.y, v.z);

        static string Quat(Quaternion q) => string.Format(CultureInfo.InvariantCulture,
            "[{0:F6},{1:F6},{2:F6},{3:F6}]", q.x, q.y, q.z, q.w);
    }
}
