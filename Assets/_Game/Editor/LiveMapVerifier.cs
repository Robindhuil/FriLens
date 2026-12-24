using System;
using System.Collections.Generic;
using System.Text;
using UnityEditor;
using UnityEngine;

namespace FriLens.EditorTools
{
    /// <summary>
    /// Checks the phone's half of the live position without a phone: messages of
    /// tools/mapping/protocol.py cut anywhere, and the map landing where the notebook meant it.
    /// The notebook's half is checked by frilens_live.py --selftest.
    /// </summary>
    public static class LiveMapVerifier
    {
        [MenuItem("FriLens/Verify Live Map")]
        public static void Verify()
        {
            var report = new StringBuilder("Live map — messages from the notebook and the pose of the map\n");
            var failures = 0;

            void Check(string name, bool ok)
            {
                report.AppendLine($"{(ok ? "ok  " : "FAIL")}  {name}");
                if (!ok)
                    failures++;
            }

            // The bytes are what protocol.encode writes, the blob holds an end of line on purpose.
            var stream = new List<byte>();
            stream.AddRange(Encoding.UTF8.GetBytes("{\"t\":\"cloud\",\"n\":4}\n"));
            stream.AddRange(new byte[] { 0, 1, 10, 2 });
            stream.AddRange(Encoding.UTF8.GetBytes("{\"t\":\"place\",\"id\":17,\"gen\":2,\"time\":12.345,\"ok\":true,"
                + "\"p\":[1.5,-0.25,3.0],\"q\":[0.0,0.707107,0.0,0.707107],\"inl\":412,\"ms\":905}\n"));
            stream.AddRange(Encoding.UTF8.GetBytes("{\"t\":\"place\",\"id\":18,\"gen\":2,\"time\":13.0,\"ok\":false,"
                + "\"inl\":21,\"ms\":880}\n"));
            var bytes = stream.ToArray();
            foreach (var chunk in new[] { 1, 7, bytes.Length })
            {
                var got = new List<MonitorReply>();
                var reader = new MonitorReader();
                for (var i = 0; i < bytes.Length; i += chunk)
                {
                    var part = new byte[Math.Min(chunk, bytes.Length - i)];
                    Buffer.BlockCopy(bytes, i, part, 0, part.Length);
                    reader.Feed(part, part.Length, got.Add);
                }
                Check($"three messages cut every {chunk} B", got.Count == 3
                    && got[0].t == "cloud" && got[0].Blob.Length == 4 && got[0].Blob[2] == 10
                    && got[1].ok && got[1].id == 17 && got[1].gen == 2 && got[1].p[1] == -0.25f
                    && got[1].inl == 412 && Mathf.Approximately(got[1].time, 12.345f)
                    && !got[2].ok && got[2].id == 18 && (got[2].p == null || got[2].p.Length == 0));
            }

            Check("a length that makes no sense is refused", Throws(() =>
            {
                var bad = Encoding.UTF8.GetBytes("{\"t\":\"cloud\",\"n\":-5}\n");
                new MonitorReader().Feed(bad, bad.Length, _ => { });
            }));

            // frilens_live.turn(90) takes +Z to +X. Unity has to read the same quaternion the same way.
            var map = new Pose(new Vector3(1.5f, -0.25f, 3f), new Quaternion(0f, 0.707107f, 0f, 0.707107f));
            var point = map.position + map.rotation * Vector3.forward;
            Check("90° of the notebook takes +Z to +X", Vector3.Distance(point, new Vector3(2.5f, -0.25f, 3f)) < 1e-4f);

            var camera = new Pose(new Vector3(4f, 1.4f, -2f), Quaternion.Euler(10f, 200f, 3f));
            var inside = LiveMap.InMap(map, camera);
            Check("camera in the map and back", Vector3.Distance(
                    map.position + map.rotation * inside.position, camera.position) < 1e-4f
                && Quaternion.Angle(map.rotation * inside.rotation, camera.rotation) < 0.05f);

            var mesh = new Mesh();
            LiveMap.Fill(mesh, new[] { Vector3.zero, new Vector3(2f, 0f, 0f) }, 0.02f);
            Check("one tetrahedron per point, at the point", mesh.vertexCount == 8 && mesh.triangles.Length == 24
                && Vector3.Distance(mesh.bounds.center, new Vector3(1f, 0f, 0f)) < 1e-4f
                && Mathf.Abs(mesh.bounds.size.x - 2.02f) < 1e-4f);
            UnityEngine.Object.DestroyImmediate(mesh);

            report.AppendLine(failures == 0 ? "All checks passed." : $"{failures} CHECK(S) FAILED.");
            if (failures == 0)
                Debug.Log(report.ToString());
            else
                Debug.LogError(report.ToString());
        }

        static bool Throws(Action action)
        {
            try
            {
                action();
                return false;
            }
            catch (System.IO.InvalidDataException)
            {
                return true;
            }
        }
    }
}
