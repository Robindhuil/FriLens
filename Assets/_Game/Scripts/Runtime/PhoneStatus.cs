using System;
using UnityEngine;

namespace FriLens
{
    /// <summary>
    /// Battery, its temperature, the thermal state and free storage, read from Android for the
    /// monitor once a second. A value the platform cannot tell (the editor, Android before 10)
    /// stays null and is left out of the message.
    ///
    /// The Android calls are compiled everywhere and guarded at run time, so the editor compiles
    /// the same code the phone runs.
    /// </summary>
    public static class PhoneStatus
    {
        public struct Reading
        {
            public float? Battery;
            public bool? Charging;
            public float? TemperatureC;
            public int? Thermal;
            public long? FreeBytes;
        }

        static AndroidJavaObject s_Activity;

        public static Reading Read()
        {
            var r = new Reading();
            if (SystemInfo.batteryLevel >= 0f)
                r.Battery = SystemInfo.batteryLevel;
            if (SystemInfo.batteryStatus != BatteryStatus.Unknown)
                r.Charging = SystemInfo.batteryStatus is BatteryStatus.Charging or BatteryStatus.Full;
            if (Application.platform != RuntimePlatform.Android)
                return r;

            try { r.FreeBytes = FreeBytes(); } catch (Exception) { }
            try { r.Thermal = Thermal(); } catch (Exception) { }
            try { r.TemperatureC = BatteryTemperature(); } catch (Exception) { }
            return r;
        }

        static AndroidJavaObject Activity()
        {
            if (s_Activity == null)
            {
                using var player = new AndroidJavaClass("com.unity3d.player.UnityPlayer");
                s_Activity = player.GetStatic<AndroidJavaObject>("currentActivity");
            }
            return s_Activity;
        }

        static long FreeBytes()
        {
            using var stat = new AndroidJavaObject("android.os.StatFs", Application.persistentDataPath);
            return stat.Call<long>("getAvailableBytes");
        }

        static int? Thermal()
        {
            using var version = new AndroidJavaClass("android.os.Build$VERSION");
            if (version.GetStatic<int>("SDK_INT") < 29)
                return null;
            using var power = Activity().Call<AndroidJavaObject>("getSystemService", "power");
            return power.Call<int>("getCurrentThermalStatus");
        }

        // registerReceiver(null, filter) hands back the sticky ACTION_BATTERY_CHANGED intent.
        // AndroidJavaObject cannot pass a typed null, so this one call goes through raw JNI.
        static float? BatteryTemperature()
        {
            using var filter = new AndroidJavaObject("android.content.IntentFilter",
                "android.intent.action.BATTERY_CHANGED");
            var activity = Activity();
            var register = AndroidJNIHelper.GetMethodID(activity.GetRawClass(), "registerReceiver",
                "(Landroid/content/BroadcastReceiver;Landroid/content/IntentFilter;)Landroid/content/Intent;", false);
            var intent = AndroidJNI.CallObjectMethod(activity.GetRawObject(), register,
                new[] { new jvalue { l = IntPtr.Zero }, new jvalue { l = filter.GetRawObject() } });
            if (AndroidJNI.ExceptionOccurred() != IntPtr.Zero)
            {
                AndroidJNI.ExceptionClear();
                return null;
            }
            if (intent == IntPtr.Zero)
                return null;

            var intentClass = AndroidJNI.GetObjectClass(intent);
            var name = AndroidJNI.NewStringUTF("temperature");
            try
            {
                var getInt = AndroidJNIHelper.GetMethodID(intentClass, "getIntExtra", "(Ljava/lang/String;I)I", false);
                var tenths = AndroidJNI.CallIntMethod(intent, getInt,
                    new[] { new jvalue { l = name }, new jvalue { i = int.MinValue } });
                return tenths == int.MinValue ? null : tenths / 10f;
            }
            finally
            {
                AndroidJNI.DeleteLocalRef(name);
                AndroidJNI.DeleteLocalRef(intentClass);
                AndroidJNI.DeleteLocalRef(intent);
            }
        }
    }
}
