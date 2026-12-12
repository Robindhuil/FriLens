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
