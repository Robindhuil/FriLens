using System;
using UnityEngine;
using UnityEngine.Rendering;

namespace FriLens
{
    /// <summary>
    /// Draws the points of the notebook's map where the notebook says the map lies
    /// (docs/2026-12-24-navrh-ziveho-testu.md).
    ///
    /// The answer is about a second old when it comes, but it says where the map is, not where
    /// the phone is, so walking on meanwhile does not spoil it. What does spoil it is ARCore
    /// jumping to other coordinates in between: such an answer is thrown away.
    ///
    /// Every answer goes to the session log with how far it moved the map as seen from the
    /// phone. The test is judged from those rows, not from memory.
    /// </summary>
    public class LiveMap : MonoBehaviour
    {
        [SerializeField] MonitorLink m_Link;
        [SerializeField] CameraTravel m_Travel;
        [SerializeField] SessionLogger m_Logger;
        [SerializeField] Transform m_Camera;

        [Tooltip("Vlastná kotva mapy, nie tá, ktorá drží prekryv budovy.")]
        [SerializeField] AnchoredRoot m_Anchored;

        [Tooltip("Body mapy v jej súradniciach. Hýbe nimi Anchored.")]
        [SerializeField] MeshFilter m_Points;

        // shortcut: nothing hides points behind a wall, they show through it; add a distance fade
        // to the material if that turns out unreadable.
        [SerializeField, Range(0.005f, 0.05f)] float m_PointSizeMeters = 0.015f;

        Mesh m_Mesh;

        /// <summary>Whether the notebook sent a map, so this run is a live test.</summary>
        public bool IsOn { get; private set; }

        /// <summary>Whether the notebook is still there. Without it the map stays where it was.</summary>
        public bool IsConnected => m_Link.Connected;

        /// <summary>Whether the map has been placed at least once.</summary>
        public bool IsPlaced { get; private set; }

        /// <summary>Snapshots in a row the notebook did not find. 0 after a found one.</summary>
        public int Missed { get; private set; }

        /// <summary>Points the last found snapshot was placed by.</summary>
        public int Inliers { get; private set; }

        /// <summary>Seconds from the last found snapshot to its answer.</summary>
        public float Delay { get; private set; }

        /// <summary>The phone in the coordinates of the map.</summary>
        public Pose CameraInMap => InMap(MapPose, new Pose(m_Camera.position, m_Camera.rotation));

        Pose MapPose => new(m_Points.transform.position, m_Points.transform.rotation);

        void OnEnable()
        {
            m_Link.CloudReceived += OnCloud;
            m_Link.Answered += OnAnswered;
        }

        void OnDisable()
        {
            m_Link.CloudReceived -= OnCloud;
            m_Link.Answered -= OnAnswered;
        }

        void OnDestroy()
        {
            if (m_Mesh != null)
                Destroy(m_Mesh);
        }

        void OnCloud(Vector3[] points)
        {
            if (m_Mesh == null)
                m_Mesh = new Mesh { name = "Live map", indexFormat = IndexFormat.UInt32 };
            Fill(m_Mesh, points, m_PointSizeMeters);
            m_Points.sharedMesh = m_Mesh;
            m_Points.gameObject.SetActive(IsPlaced);  // nobody knows where it lies before the first answer
            IsOn = true;
            Log($"vps-map {points.Length} points");
        }

        void OnAnswered(MonitorReply reply)
        {
            var delay = Time.time - reply.time;
            if (reply.gen != m_Travel.JumpGeneration)
            {
                Log($"vps {reply.id}; stale; gen {reply.gen} now {m_Travel.JumpGeneration}");
                return;
            }

            if (!reply.ok || reply.p?.Length != 3 || reply.q?.Length != 4)
            {
                Missed++;
                Log($"vps {reply.id}; not-found; inl {reply.inl}; ms {reply.ms}; delay {delay:F2} s");
                return;
            }

            var map = new Pose(new Vector3(reply.p[0], reply.p[1], reply.p[2]),
                new Quaternion(reply.q[0], reply.q[1], reply.q[2], reply.q[3]));
            var moved = IsPlaced
                ? Vector3.Distance(CameraInMap.position,
                    InMap(map, new Pose(m_Camera.position, m_Camera.rotation)).position)
                : 0f;

            m_Anchored.PlaceAt(map);
            m_Points.gameObject.SetActive(true);
            IsPlaced = true;
            Missed = 0;
            Inliers = reply.inl;
            Delay = delay;
            var where = FormattableString.Invariant(
                $"{map.position.x:F3} {map.position.y:F3} {map.position.z:F3} yaw {map.rotation.eulerAngles.y:F2}");
            Log($"vps {reply.id}; ok; inl {reply.inl}; ms {reply.ms}; delay {delay:F2} s; moved {moved:F3} m; map {where}");
        }

        /// <summary>A camera of the world in the coordinates of a map lying at the given pose.</summary>
        public static Pose InMap(Pose map, Pose camera)
        {
            var back = Quaternion.Inverse(map.rotation);
            return new Pose(back * (camera.position - map.position), back * camera.rotation);
        }

        /// <summary>One small tetrahedron per point: visible from every side with four vertices.</summary>
        public static void Fill(Mesh mesh, Vector3[] points, float size)
        {
            var corners = new[]
            {
                new Vector3(1, 1, 1), new Vector3(1, -1, -1), new Vector3(-1, 1, -1), new Vector3(-1, -1, 1)
            };
            var faces = new[] { 0, 1, 2, 0, 3, 1, 0, 2, 3, 1, 3, 2 };
            var vertices = new Vector3[points.Length * corners.Length];
            var triangles = new int[points.Length * faces.Length];
            for (var i = 0; i < points.Length; i++)
            {
                for (var c = 0; c < corners.Length; c++)
                    vertices[i * corners.Length + c] = points[i] + corners[c] * (size / 2f);
                for (var f = 0; f < faces.Length; f++)
                    triangles[i * faces.Length + f] = i * corners.Length + faces[f];
            }

            mesh.Clear();
            mesh.vertices = vertices;
            mesh.triangles = triangles;
            mesh.RecalculateBounds();
        }

        void Log(FormattableString label)
        {
            if (m_Logger != null)
                m_Logger.MarkEvent(FormattableString.Invariant(label));
        }
    }
}
