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
            report.AppendLine("MappingTrigger — 0.30 m, 10°, nothing above 30°/s, 0.5 s after tracking starts");
            var failures = 0;
            Func<float, bool> always = _ => true;

            // 3 m straight at 1 m/s: the first at 0.5 s (tracking settles), then one per step. At
            // 30 fps a frame moves 3.3 cm, so 0.30 m is only passed on the tenth frame (0.33 m).
            failures += Check(report, "walk 3 m", Run(3f, t => (new Vector3(0, 1.4f, t), 0f), always),
                8, 9);
            // Turning on the spot at 20°/s for 3 s: the first at 0.5 s, then one per 10°.
            failures += Check(report, "turn 60° slowly", Run(3f, t => (Vector3.zero, 20f * t), always),
                5, 6);
            // 90°/s for 1 s, then still for 1 s: nothing during the turn, one after it.
            var fast = Run(2f, t => (Vector3.zero, Mathf.Min(t, 1f) * 90f), always);
            failures += Check(report, "fast turn, total", fast, 1, 1);
            failures += Check(report, "fast turn, during it", CountBetween(fast, 0f, 1f), 0, 0);
            // No tracking, no snapshots.
            failures += Check(report, "walk without tracking",
                Run(3f, t => (new Vector3(0, 1.4f, t), 0f), _ => false), 0, 0);
            // Tracking comes back at 1 s: nothing before 1.5 s, the pose right after a restart is junk.
            var restart = Run(3f, t => (new Vector3(0, 1.4f, t), 0f), t => t >= 1f);
            failures += Check(report, "after tracking returns, nothing for 0.5 s",
                CountBetween(restart, -1f, 1.49f), 0, 0);
            failures += Check(report, "after tracking returns, then snapshots", restart, 5, 6);
            // Standing still with ARCore's jitter: only the first.
            var noise = new System.Random(3);
            failures += Check(report, "jitter while standing", Run(5f, t => (
                new Vector3(Jitter(noise, 0.005f), 1.4f, Jitter(noise, 0.005f)), Jitter(noise, 0.2f)),
                always), 1, 1);

            report.AppendLine();
            report.AppendLine(failures == 0 ? "All checks passed." : $"{failures} CHECK(S) FAILED.");
            if (failures == 0)
                Debug.Log(report.ToString());
            else
                Debug.LogError(report.ToString());
        }

        /// <summary>Times of the snapshots taken for a motion given as position and yaw over time.</summary>
        static float[] Run(float seconds, Func<float, (Vector3, float)> motion, Func<float, bool> tracking)
        {
            var trigger = new MappingTrigger();
            var taken = new System.Collections.Generic.List<float>();
            var frames = Mathf.RoundToInt(seconds * Fps);
            for (var i = 0; i <= frames; i++)
            {
                var t = i / Fps;
                var (position, yaw) = motion(t);
                var rotation = Quaternion.Euler(0f, yaw, 0f);
                if (!trigger.Due(t, position, rotation, tracking(t)))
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
