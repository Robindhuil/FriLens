# Plán implementácie: mapovací režim vo FriLens

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development
> (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use
> checkbox (`- [ ]`) syntax for tracking.

**Cieľ:** FriLens vie na tlačidlo `map` ukladať snímky kamery s pózou do telefónu a celý čas
posiela pózu, náhľad, body ARCore a snímky do `frilens_monitor.py` cez `adb reverse`.

**Architektúra:** Tri nové runtime triedy. `MappingTrigger` je čistá logika „kedy snímku“,
overená editorovým overovačom. `MappingCapture` drží prechod: priečinok `-mapN`, `frames.csv`,
`capture.json`, konverziu obrazu z ARCore a zápis JPEG na pozadí. `MonitorLink` posiela správy
podľa `tools/mapping/protocol.py` z vlákna na pozadí a kým nikto nepočúva, správy ani nestavia.
HUD dostane tlačidlo `map` vedľa `rec`, `SceneWiring` doplní komponenty do scény.

**Technológie:** Unity 6000.4.11f1, AR Foundation a ARCore 6.4.3 (`XRCpuImage.ConvertAsync`,
`TryGetIntrinsics`, konfigurácie kamery, `ARPointCloudManager`), `ImageConversion.EncodeArrayToJPG`,
`System.Net.Sockets`.

**Spec:** [návrh domáceho testu](2026-12-12-navrh-domaceho-testu-mapovania.md), časti *Dáta
v telefóne* a *Spojenie s notebookom*. Monitor je hotový z
[plánu 1](2026-12-12-plan-monitora-mapovania.md).

**Overenie v Unity** ide cez Unity MCP: kompilácia (konzola), menu `FriLens/Verify Mapping
Trigger`. `FriLens/Wire Scene` a Play mode menia otvorenú scénu, takže **pred nimi sa treba
spýtať Robina**, ktorý v Unity pracuje. Build si spúšťa Robin sám.

---

## Súbory

| súbor | čo robí |
|---|---|
| `Assets/_Game/Scripts/Runtime/MappingTrigger.cs` (nový) | 30 cm / 10° od poslednej snímky, nie pri otáčaní nad 60°/s |
| `Assets/_Game/Editor/MappingTriggerVerifier.cs` (nový) | menu `FriLens/Verify Mapping Trigger`: umelé pohyby so známym výsledkom |
| `Assets/_Game/Scripts/Runtime/MonitorLink.cs` (nový) | TCP na `127.0.0.1:47800`: `pose`, `img`, `points`, `snap` |
| `Assets/_Game/Scripts/Runtime/MappingCapture.cs` (nový) | prechod `-mapN`: JPEG, `frames.csv`, `capture.json` |
| `Assets/_Game/UI/DiagnosticsHud.uxml` | tlačidlo `btn-map` |
| `Assets/_Game/Scripts/Runtime/DiagnosticsHudView.cs` | `MapToggled`, `SetMapping` |
| `Assets/_Game/Scripts/Runtime/DiagnosticsHud.cs` | `m_Capture`, prepínanie a počet snímok |
| `Assets/_Game/Editor/SceneWiring.cs` | pridá `MonitorLink`, `MappingCapture`, `ARPointCloudManager` |
| `Assets/_Game/Editor/AndroidBuilder.cs` | `forceInternetPermission`, verzia `0.4.0-alpha` / 16 |
| `tools/pull-logs.ps1` | sťahuje aj priečinky `-mapN` |
| `CHANGELOG.md` | sekcia `0.4.0-alpha` |

**Prečo `capture.json`** (navyše oproti specu): appka je zamknutá na výšku, ale obraz z ARCore
je v orientácii senzora (na šírku). `frilens_map.py` potrebuje vedieť orientáciu obrazovky
a transformáciu obrazu, aby pózu kamery Unity previedol na pózu snímky. Je to jeden súbor na
prechod, nie stĺpec na snímku.

**Neisté miesto, ktoré sa overí až na telefóne:** `XRCpuImage.Transformation`. Unity
`EncodeArrayToJPG` čaká riadky odspodu, obraz z ARCore ide zhora. Predvolené je `MirrorX`
(otočí poradie riadkov). Prvá snímka z telefónu nesmie byť hore nohami ani zrkadlová; ak je,
mení sa pole `m_Transformation` v inšpektore, nie kód.

Commity bez traileru `Co-Authored-By`. Do commitov ísť len so súbormi z tejto úlohy, Robin
v Unity pracuje na inom.

---

### Task 1: Kedy urobiť snímku

**Files:**
- Create: `Assets/_Game/Editor/MappingTriggerVerifier.cs`
- Create: `Assets/_Game/Scripts/Runtime/MappingTrigger.cs`

- [ ] **Step 1: Overovač**

```csharp
using System;
using System.Text;
using UnityEditor;
using UnityEngine;

namespace FriLens.EditorTools
{
    /// <summary>
    /// Drives <see cref="MappingTrigger"/> with made-up motion whose right answer is known.
    ///
    /// On the phone the only symptom of a wrong trigger is a map with holes or a phone full of
    /// near-identical photographs, and both show up only after the notebook has spent minutes on
    /// them. Here each rule of the spec (30 cm, 10°, nothing while turning fast, nothing without
    /// tracking, no snapshots from standing still) is one case with one number.
    /// </summary>
    public static class MappingTriggerVerifier
    {
        const float Fps = 30f;

        [MenuItem("FriLens/Verify Mapping Trigger")]
        public static void Verify()
        {
            var report = new StringBuilder();
            report.AppendLine("MappingTrigger — 0.30 m, 10°, nothing above 60°/s");
            var failures = 0;

            // 3 m straight at 1 m/s: the first frame plus one per 0.30 m, give or take a frame.
            failures += Check(report, "walk 3 m", Run(3f, t => (new Vector3(0, 1.4f, t), 0f), true),
                10, 11);
            // Turning on the spot at 20°/s for 3 s: the first plus one per 10°.
            failures += Check(report, "turn 60° slowly", Run(3f, t => (Vector3.zero, 20f * t), true),
                6, 7);
            // 90°/s for 1 s, then still for 1 s: the first frame, nothing during the turn, one after.
            var fast = Run(2f, t => (Vector3.zero, Mathf.Min(t, 1f) * 90f), true);
            failures += Check(report, "fast turn, total", fast, 2, 2);
            failures += Check(report, "fast turn, during it", CountBetween(fast, 0.05f, 1f), 0, 0);
            // No tracking, no snapshots.
            failures += Check(report, "walk without tracking",
                Run(3f, t => (new Vector3(0, 1.4f, t), 0f), false), 0, 0);
            // Standing still with ARCore's jitter: only the first.
            var noise = new System.Random(3);
            failures += Check(report, "jitter while standing", Run(5f, t => (
                new Vector3(Jitter(noise, 0.005f), 1.4f, Jitter(noise, 0.005f)), Jitter(noise, 0.2f)),
                true), 1, 1);

            report.AppendLine();
            report.AppendLine(failures == 0 ? "All checks passed." : $"{failures} CHECK(S) FAILED.");
            if (failures == 0)
                Debug.Log(report.ToString());
            else
                Debug.LogError(report.ToString());
        }

        /// <summary>Times of the snapshots taken for a motion given as position and yaw over time.</summary>
        static float[] Run(float seconds, Func<float, (Vector3, float)> motion, bool tracking)
        {
            var trigger = new MappingTrigger();
            var taken = new System.Collections.Generic.List<float>();
            var frames = Mathf.RoundToInt(seconds * Fps);
            for (var i = 0; i <= frames; i++)
            {
                var t = i / Fps;
                var (position, yaw) = motion(t);
                var rotation = Quaternion.Euler(0f, yaw, 0f);
                if (!trigger.Due(t, position, rotation, tracking))
                    continue;
                trigger.Taken(position, rotation);
                taken.Add(t);
            }
            return taken.ToArray();
        }

        static float[] CountBetween(float[] times, float from, float to)
            => Array.FindAll(times, t => t > from && t < to);

        static float Jitter(System.Random random, float amplitude)
            => (float)(random.NextDouble() * 2 - 1) * amplitude;

        static int Check(StringBuilder report, string name, float[] taken, int min, int max)
        {
            var ok = taken.Length >= min && taken.Length <= max;
            report.AppendLine($"{(ok ? "ok   " : "FAIL ")} {name}: {taken.Length} snapshots "
                + $"(expected {min}–{max})");
            return ok ? 0 : 1;
        }
    }
}
```

- [ ] **Step 2: Musí sa nedať skompilovať**

Unity MCP: prečítať konzolu.
Expected: `error CS0246: The type or namespace name 'MappingTrigger' could not be found`.

- [ ] **Step 3: `MappingTrigger.cs`**

```csharp
using UnityEngine;

namespace FriLens
{
    /// <summary>
    /// Decides when the mapping pass takes a snapshot: after 30 cm or 10° since the last one,
    /// never while the camera turns faster than 60°/s.
    ///
    /// A map needs overlap between neighbouring photographs, not one per frame. A step in space
    /// keeps the count proportional to the ground covered rather than to the time spent. A fast
    /// turn smears the image, so a snapshot that is due waits until the turn slows instead of
    /// being taken blurred. Pure, so an editor verifier can drive it with made-up motion.
    /// </summary>
    public sealed class MappingTrigger
    {
        public float StepMeters = 0.30f;
        public float StepDegrees = 10f;
        public float MaxDegreesPerSecond = 60f;

        bool m_HasPrevious;
        float m_PreviousTime;
        Quaternion m_PreviousRotation;

        bool m_HasTaken;
        Vector3 m_TakenPosition;
        Quaternion m_TakenRotation;

        /// <summary>Angular speed of the camera over the last frame, in degrees per second.</summary>
        public float DegreesPerSecond { get; private set; }

        /// <summary>Feeds one frame. True when a snapshot is due now.</summary>
        public bool Due(float time, Vector3 position, Quaternion rotation, bool tracking)
        {
            if (m_HasPrevious && time > m_PreviousTime)
                DegreesPerSecond = Quaternion.Angle(m_PreviousRotation, rotation) / (time - m_PreviousTime);
            m_HasPrevious = true;
            m_PreviousTime = time;
            m_PreviousRotation = rotation;

            if (!tracking || DegreesPerSecond > MaxDegreesPerSecond)
                return false;
            if (!m_HasTaken)
                return true;
            return Vector3.Distance(position, m_TakenPosition) >= StepMeters
                || Quaternion.Angle(rotation, m_TakenRotation) >= StepDegrees;
        }

        /// <summary>Call when a snapshot was actually started; the next one is measured from here.</summary>
        public void Taken(Vector3 position, Quaternion rotation)
        {
            m_HasTaken = true;
            m_TakenPosition = position;
            m_TakenRotation = rotation;
        }

        public void Reset()
        {
            m_HasPrevious = false;
            m_HasTaken = false;
            DegreesPerSecond = 0f;
        }
    }
}
```

- [ ] **Step 4: Overovač musí prejsť**

Unity MCP: počkať na kompiláciu, konzola bez chýb, potom spustiť menu `FriLens/Verify Mapping
Trigger`.
Expected v konzole: šesť riadkov `ok` a `All checks passed.`

- [ ] **Step 5: Commit**

```powershell
git add Assets/_Game/Scripts/Runtime/MappingTrigger.cs Assets/_Game/Scripts/Runtime/MappingTrigger.cs.meta Assets/_Game/Editor/MappingTriggerVerifier.cs Assets/_Game/Editor/MappingTriggerVerifier.cs.meta
git commit -m "feat(mapping): kedy mapovací režim urobí snímku, s overovačom"
```

---

### Task 2: Spojenie s monitorom

**Files:**
- Create: `Assets/_Game/Scripts/Runtime/MonitorLink.cs`

- [ ] **Step 1: `MonitorLink.cs`**

```csharp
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
        }

        /// <summary>One mapping snapshot, so the monitor can draw coverage.</summary>
        public void SendSnap(float time, Vector3 position, Quaternion rotation)
        {
            if (m_Connected)
                Post("snap", TimeField(time) + ",\"p\":" + Vec(position) + ",\"q\":" + Quat(rotation));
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
```

- [ ] **Step 2: Kompilácia**

Unity MCP: konzola bez chýb.

- [ ] **Step 3: Commit**

```powershell
git add Assets/_Game/Scripts/Runtime/MonitorLink.cs Assets/_Game/Scripts/Runtime/MonitorLink.cs.meta
git commit -m "feat(mapping): MonitorLink posiela pózu, náhľad a body ARCore na notebook"
```

---

### Task 3: Mapovací prechod

**Files:**
- Create: `Assets/_Game/Scripts/Runtime/MappingCapture.cs`

- [ ] **Step 1: `MappingCapture.cs`**

```csharp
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

        [SerializeField] ARCameraManager m_CameraManager;
        [SerializeField] Transform m_Camera;
        [SerializeField] SessionLogger m_Logger;
        [SerializeField] MonitorLink m_Link;

        [SerializeField] float m_StepMeters = 0.30f;
        [SerializeField] float m_StepDegrees = 10f;
        [SerializeField] float m_MaxDegreesPerSecond = 60f;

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
            public byte[] Rgb;
            public int Width, Height;
        }

        readonly MappingTrigger m_Trigger = new();
        BlockingCollection<Job> m_Jobs;
        Thread m_Worker;
        StreamWriter m_Frames;
        string m_Folder = "";
        int m_PassCount;
        int m_Busy;
        int m_Saved;
        int m_Failed;

        public bool IsCapturing { get; private set; }

        /// <summary>Snapshots started in this pass.</summary>
        public int SnapshotCount { get; private set; }

        /// <summary>Snapshots already written to the phone.</summary>
        public int SavedCount => Volatile.Read(ref m_Saved);

        public string FolderPath => m_Folder;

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

        void OnDisable() => SetCapturing(false);

        void Begin()
        {
            if (m_CameraManager == null || m_Camera == null)
            {
                Mark("map-unavailable; no AR camera");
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
                File.WriteAllText(Path.Combine(m_Folder, "capture.json"), CaptureInfo(configuration));
            }
            catch (Exception e)
            {
                Mark($"map-failed {e.GetType().Name}: {e.Message}");
                m_Frames?.Dispose();
                m_Frames = null;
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

            m_Jobs = new BlockingCollection<Job>(32);
            m_Worker = new Thread(Write) { IsBackground = true, Name = "FriLens map writer" };
            m_Worker.Start();
            IsCapturing = true;
            Mark($"map-start {m_PassCount}; {Path.GetFileName(m_Folder)}; camera {configuration}");
        }

        void End()
        {
            IsCapturing = false;
            m_Jobs.CompleteAdding();
            if (!m_Worker.Join(5000))
                Mark("map-writer still busy after 5 s");
            m_Frames.Dispose();
            m_Frames = null;
            Mark($"map-stop {m_PassCount}; saved {SavedCount} of {SnapshotCount}; failed {m_Failed}");
        }

        void LateUpdate()
        {
            if (!IsCapturing)
                return;

            var now = Time.time;
            var position = m_Camera.position;
            var rotation = m_Camera.rotation;
            var tracking = ARSession.state == ARSessionState.SessionTracking
                && ARSession.notTrackingReason == NotTrackingReason.None;
            if (!m_Trigger.Due(now, position, rotation, tracking))
                return;

            // The previous snapshot is still converting: stay due and try on the next frame.
            if (Interlocked.CompareExchange(ref m_Busy, 1, 0) != 0)
                return;
            if (!m_CameraManager.TryAcquireLatestCpuImage(out var image))
            {
                Interlocked.Exchange(ref m_Busy, 0);
                return;
            }

            m_CameraManager.TryGetIntrinsics(out var k);
            var index = SnapshotCount++;
            m_Trigger.Taken(position, rotation);
            var row = Row(index, now, position, rotation, k, image.width, image.height,
                m_Trigger.DegreesPerSecond);

            var jobs = m_Jobs;
            image.ConvertAsync(new XRCpuImage.ConversionParams(image, TextureFormat.RGB24, m_Transformation),
                (status, used, data) =>
                {
                    try
                    {
                        if (status == XRCpuImage.AsyncConversionStatus.Ready && !jobs.IsAddingCompleted)
                        {
                            jobs.Add(new Job
                            {
                                Index = index, Row = row, Rgb = data.ToArray(),
                                Width = used.outputDimensions.x, Height = used.outputDimensions.y
                            });
                        }
                        else
                        {
                            Interlocked.Increment(ref m_Failed);
                        }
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
                }
                catch (Exception e)
                {
                    Interlocked.Increment(ref m_Failed);
                    Debug.LogWarning($"{nameof(MappingCapture)}: snapshot {job.Index} not saved: {e.Message}");
                }
            }
        }

        string SelectResolution()
        {
            try
            {
                using var configurations = m_CameraManager.GetConfigurations(Allocator.Temp);
                XRCameraConfiguration? best = null;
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

            var current = m_CameraManager.currentConfiguration;
            return current.HasValue
                ? $"{current.Value.resolution.x}x{current.Value.resolution.y}"
                : "unknown";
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
```

`tracking` v `frames.csv` je vždy `Tracking`, lebo bez sledovania sa snímka nerobí. Stĺpec
ostáva podľa specu, aby sa formát nemenil, keby sa to pravidlo raz uvoľnilo.

- [ ] **Step 2: Kompilácia**

Unity MCP: konzola bez chýb.

- [ ] **Step 3: Commit**

```powershell
git add Assets/_Game/Scripts/Runtime/MappingCapture.cs Assets/_Game/Scripts/Runtime/MappingCapture.cs.meta
git commit -m "feat(mapping): mapovací prechod ukladá snímky s pózou do telefónu"
```

---

### Task 4: Tlačidlo `map` a zapojenie scény

**Files:**
- Modify: `Assets/_Game/UI/DiagnosticsHud.uxml`
- Modify: `Assets/_Game/Scripts/Runtime/DiagnosticsHudView.cs`
- Modify: `Assets/_Game/Scripts/Runtime/DiagnosticsHud.cs`
- Modify: `Assets/_Game/Editor/SceneWiring.cs`

- [ ] **Step 1: UXML**

Za riadok s `btn-rec`:

```xml
      <!-- Mapovací režim: snímky s pózou do telefónu pre mapu z obrazu (ADR 012). -->
      <ui:Button name="btn-map" class="btn-step btn-wide" text="map" />
```

- [ ] **Step 2: View**

V `DiagnosticsHudView.cs` pridať pole `readonly Button m_Map;` k ostatným tlačidlám, udalosť
`public event Action MapToggled;` pod `RecordToggled`, v konštruktore za `m_Record.clicked …`:

```csharp
            m_Map = m_Root.Q<Button>("btn-map");
            m_Map.clicked += () => MapToggled?.Invoke();
```

a za `SetRecording`:

```csharp
        /// <summary>Či beží mapovací prechod a koľko snímok je uložených.</summary>
        public void SetMapping(bool mapping, int saved)
        {
            m_Map.text = mapping ? $"MAP {saved}" : "map";
            m_Map.EnableInClassList("btn-step--on", mapping);
        }
```

- [ ] **Step 3: HUD**

V `DiagnosticsHud.cs`:
- pole `[SerializeField] MappingCapture m_Capture;` pod `m_Confidence`,
- v odhlasovaní `m_View.MapToggled -= OnMapToggled;` za `RecordToggled`,
- v `EnsureView` `m_View.MapToggled += OnMapToggled;` za `RecordToggled` a za
  `m_View.SetRecording(…)` riadok `m_View.SetMapping(false, 0);`,
- v `Update` za `UpdateLog();` riadok `UpdateMapping();`,
- za `OnRecordToggled`:

```csharp
        void OnMapToggled()
        {
            if (m_Capture == null)
                return;

            m_Capture.SetCapturing(!m_Capture.IsCapturing);
            UpdateMapping();
        }

        void UpdateMapping()
        {
            if (m_Capture != null)
                m_View.SetMapping(m_Capture.IsCapturing, m_Capture.SavedCount);
        }
```

- [ ] **Step 4: SceneWiring**

V `SceneWiring.Wire()` pred `report.AppendLine("wired: …")`:

```csharp
            // Mapovací režim (ADR 012): snímky s pózou do telefónu a živý obraz na notebook.
            // Body ARCore potrebuje len monitor; manažér patrí na XR Origin, kde je ARAnchorManager.
            var pointClouds = Object.FindAnyObjectByType<ARPointCloudManager>(FindObjectsInactive.Include);
            if (pointClouds == null && anchors != null)
            {
                pointClouds = Undo.AddComponent<ARPointCloudManager>(anchors.gameObject);
                report.AppendLine($"added ARPointCloudManager to {anchors.gameObject.name}");
            }

            var link = Object.FindAnyObjectByType<MonitorLink>(FindObjectsInactive.Include);
            if (link == null)
            {
                link = Undo.AddComponent<MonitorLink>(travel.gameObject);
                report.AppendLine($"added MonitorLink to {travel.gameObject.name}");
            }
            Set(link, "m_Camera", arCamera.transform);
            Set(link, "m_CameraManager", arCamera);
            Set(link, "m_PointClouds", pointClouds);

            var capture = Object.FindAnyObjectByType<MappingCapture>(FindObjectsInactive.Include);
            if (capture == null)
            {
                capture = Undo.AddComponent<MappingCapture>(travel.gameObject);
                report.AppendLine($"added MappingCapture to {travel.gameObject.name}");
            }
            Set(capture, "m_CameraManager", arCamera);
            Set(capture, "m_Camera", arCamera.transform);
            Set(capture, "m_Logger", logger);
            Set(capture, "m_Link", link);
            Set(hud, "m_Capture", capture);
```

a do riadku `wired: …` doplniť `, link(camera, camera manager, point clouds), capture(camera
manager, camera, logger, link), hud.m_Capture`.

- [ ] **Step 5: Kompilácia**

Unity MCP: konzola bez chýb.

- [ ] **Step 6: Zapojiť scénu (len s Robinovým súhlasom)**

`FriLens/Wire Scene` scénu uloží. Pred spustením sa spýtať, či Robin nemá v `FriLensTest`
neuložené zmeny. Potom Unity MCP: menu `FriLens/Wire Scene`.
Expected v konzole: `added ARPointCloudManager to …`, `added MonitorLink to …`,
`added MappingCapture to …`, `scene saved: Assets/_Game/Scenes/FriLensTest.unity`.

- [ ] **Step 7: Commit**

```powershell
git add Assets/_Game/UI/DiagnosticsHud.uxml Assets/_Game/Scripts/Runtime/DiagnosticsHudView.cs Assets/_Game/Scripts/Runtime/DiagnosticsHud.cs Assets/_Game/Editor/SceneWiring.cs Assets/_Game/Scenes/FriLensTest.unity
git commit -m "feat(mapping): tlačidlo map v HUD a zapojenie do scény"
```

Ak má scéna aj Robinove zmeny, scénu do commitu nedávať a povedať mu to.

---

### Task 5: Build, sťahovanie a záznam zmien

**Files:**
- Modify: `Assets/_Game/Editor/AndroidBuilder.cs`
- Modify: `tools/pull-logs.ps1`
- Modify: `CHANGELOG.md`

- [ ] **Step 1: AndroidBuilder**

`Version = "0.4.0-alpha"`, `VersionCode = 16`, a za `PlayerSettings.Android.bundleVersionCode = VersionCode;`:

```csharp
            // MonitorLink otvára TCP na 127.0.0.1 (adb reverse k notebooku). Bez povolenia
            // INTERNET Android socket odmietne a monitor nedostane nič, appka o tom nepovie.
            PlayerSettings.Android.forceInternetPermission = true;
```

- [ ] **Step 2: pull-logs.ps1**

Za cyklus `foreach ($file in $files) { … }` (a mimo `else`):

```powershell
# Priečinky mapovacích prechodov (-mapN): snímky, frames.csv, capture.json.
$dirs = & $adb shell "ls -d $remote/frilens-*-map* 2>/dev/null" | ForEach-Object { $_.Trim() } | Where-Object { $_ }
foreach ($dir in $dirs) {
    $name = Split-Path $dir -Leaf
    $target = Join-Path $Out $name
    if (Test-Path (Join-Path $target 'frames.csv')) {
        Write-Host "už je   $name\"
        continue
    }
    & $adb pull $dir $Out | Out-Null
    Write-Host "stiahnutý $name\ ($((Get-ChildItem $target -Filter *.jpg).Count) snímok)"
}
```

a hlavičkový komentár doplniť o „aj priečinky mapovacích prechodov“.

- [ ] **Step 3: CHANGELOG**

Nad `## [0.3.2-alpha] — nevydané`:

```markdown
## [0.4.0-alpha] — nevydané

Prvá verzia pre mapovanie interiéru telefónom
([ADR 012](docs/decisions/012-poloha-z-obrazu-namiesto-znaciek.md),
[návrh domáceho testu](docs/2026-12-12-navrh-domaceho-testu-mapovania.md)).

### Added

- **Mapovací režim**, tlačidlo `map` vedľa `rec`. Každých 30 cm alebo 10° otočenia uloží snímku
  kamery z ARCore (najviac 1920×1080, JPEG 90) s pózou a intrinzikami do priečinka
  `frilens-…-mapN` vedľa logu: `NNNNN.jpg`, `frames.csv`, `capture.json`. Pri otáčaní nad 60°/s
  snímku odloží, kým sa pohyb nespomalí. Tlačidlo ukazuje počet uložených snímok.
- **Spojenie s monitorom na notebooku** cez USB (`adb reverse`, port 47800): póza 10×
  za sekundu, náhľad 2× za sekundu, body ARCore raz za sekundu a každá snímka. Kým monitor
  nebeží, appka správy ani nestavia.
- Udalosti `map-start …`, `map-stop …; saved N of M; failed K` v hlavnom logu.

### Changed

- Appka si pýta povolenie `INTERNET`. Bez neho Android nepustí ani spojenie na `127.0.0.1`.
- Zmena rozlíšenia kamery pri zapnutí `map` môže na chvíľu prerušiť sledovanie, rovnako ako
  `rec`: zapínať pred prechodom, nie počas neho.
```

- [ ] **Step 4: Commit**

```powershell
git add Assets/_Game/Editor/AndroidBuilder.cs tools/pull-logs.ps1 CHANGELOG.md
git commit -m "chore(build): 0.4.0-alpha s mapovacím režimom, sťahovanie priečinkov -mapN"
```

---

### Task 6: Skúška v editore proti monitoru (len s Robinovým súhlasom)

V editore beží FriLens v režime Preview (bez ARCore), takže snímky nevzniknú, ale `MonitorLink`
sa pripojí rovno na `127.0.0.1:47800` a posiela pózu kamery z `PreviewCameraRig`. Overí sa tým
celý formát správ z C# proti Pythonu, ešte bez telefónu.

- [ ] **Step 1: Monitor**

V karte terminálu: `PY tools\mapping\frilens_monitor.py live --rrd <scratchpad>\editor.rrd`

- [ ] **Step 2: Play mode**

Spýtať sa Robina, potom Unity MCP: vstúpiť do Play mode na 15 s, pohnúť sa nedá, stačí stáť.
Expected v termináli monitora: `telefón pripojený` a žiadna `rozbitá správa`. Po výstupe
z Play mode `spojenie s telefónom skončilo`.

- [ ] **Step 3: Záznam**

`rerun rrd verify <scratchpad>\editor.rrd` prejde a `rerun rrd print` ukáže `/world/phone`
a `/world/trajectory/0`. `img` ani `points` v editore neprídu, lebo nie je ARCore.

---

## Čo potom na telefóne (mimo tohto plánu)

Build `FriLens > Build Android 0.4.0-alpha` spúšťa Robin. Prvý beh doma:

1. `live` monitor, telefón na kábli, FriLens, počkať na `Tracking`.
2. `map`, prejsť jednu miestnosť, `map` znova.
3. `pull-logs.ps1`, otvoriť `00000.jpg`: nesmie byť hore nohami ani zrkadlový. Inak zmeniť
   `m_Transformation` na `MappingCapture`.
4. V `capture.json` skontrolovať rozlíšenie, vo `frames.csv` intrinziky (nenulové `fx`).

## Výsledok (2026-12-12)

- Úlohy 1 – 5 hotové, kompilácia bez chýb a varovaní, `FriLens/Verify Mapping Trigger` 6/6.
- `FriLens/Wire Scene` pridal `ARPointCloudManager` na XR Origin a `MonitorLink`
  s `MappingCapture` na objekt FriLens. Scéna pri tom uložila aj predvolené hodnoty polí z 0.3.2
  (`m_RequireSettle`, `m_TraceSamplesPerSecond`, …), ktoré v nej doteraz chýbali.
  `MarkerAlignment.m_Camera` je prázdne, ale kód má záložnú hodnotu `Camera.main`.
- Skúška v editore proti `frilens_monitor.py live`: 174 póz za 35 s, žiadna rozbitá správa,
  `rerun rrd verify` prešiel. Formát správ z C# teda sedí s Pythonom.
- Postreh: bez pripojeného telefónu `adb reverse` pri štarte čaká na démon adb, takže monitor
  prijme spojenie o pár sekúnd neskôr a hlási „kábel: 2 s bez dát“. S telefónom na kábli sa to
  nedeje; ak bude prekážať, `adb reverse` pôjde do vlákna.
- Na telefóne ostáva overiť orientáciu snímok (`m_Transformation`), intrinziky a rýchlosť zápisu.
