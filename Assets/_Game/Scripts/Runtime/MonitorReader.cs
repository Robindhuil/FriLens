using System;
using System.IO;
using System.Text;
using UnityEngine;

namespace FriLens
{
    /// <summary>
    /// One message from the notebook. The fields are the JSON keys of tools/mapping/protocol.py,
    /// each message carries only some of them.
    /// </summary>
    [Serializable]
    public sealed class MonitorReply
    {
        public string t;
        public int id;
        public int gen;
        public float time;
        public bool ok;
        public float[] p;
        public float[] q;
        public int inl;
        public int ms;
        public int n;

        [NonSerialized] public byte[] Blob;
    }

    /// <summary>
    /// Splits the byte stream from the notebook into messages, however TCP chops it: a line of
    /// JSON, then as many bytes as its "n" says. The counterpart of Reader in protocol.py.
    /// </summary>
    public sealed class MonitorReader
    {
        const int MaxLine = 64 * 1024;
        const int MaxBlob = 16 * 1024 * 1024;

        byte[] m_Buffer = new byte[MaxLine];
        int m_Count;

        public void Feed(byte[] data, int count, Action<MonitorReply> received)
        {
            if (m_Count + count > m_Buffer.Length)
                Array.Resize(ref m_Buffer, Math.Max(m_Buffer.Length * 2, m_Count + count));
            Buffer.BlockCopy(data, 0, m_Buffer, m_Count, count);
            m_Count += count;

            while (true)
            {
                var newline = Array.IndexOf(m_Buffer, (byte)'\n', 0, m_Count);
                if (newline < 0)
                {
                    if (m_Count > MaxLine)
                        throw new InvalidDataException("header without an end of line");
                    return;
                }

                var reply = JsonUtility.FromJson<MonitorReply>(Encoding.UTF8.GetString(m_Buffer, 0, newline));
                if (reply == null || reply.n < 0 || reply.n > MaxBlob)
                    throw new InvalidDataException("header that makes no sense");
                var end = newline + 1 + reply.n;
                if (m_Count < end)
                    return;

                reply.Blob = new byte[reply.n];
                Buffer.BlockCopy(m_Buffer, newline + 1, reply.Blob, 0, reply.n);
                m_Count -= end;
                Buffer.BlockCopy(m_Buffer, end, m_Buffer, 0, m_Count);
                received(reply);
            }
        }
    }
}
