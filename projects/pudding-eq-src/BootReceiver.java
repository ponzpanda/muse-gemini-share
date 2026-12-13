package app.muse.puddingeq;

import android.Manifest;
import android.app.Notification;
import android.app.NotificationChannel;
import android.app.NotificationManager;
import android.app.PendingIntent;
import android.content.BroadcastReceiver;
import android.content.Context;
import android.content.Intent;
import android.content.SharedPreferences;
import android.content.pm.PackageManager;
import android.os.Build;

/**
 * Handles BOOT_COMPLETED.
 * On Android 15+ (targetSdk 35+), launching a mediaPlayback foreground service
 * directly from BOOT_COMPLETED throws ForegroundServiceStartNotAllowedException.
 * Post a tap-to-start notification instead when direct start is restricted.
 */
public class BootReceiver extends BroadcastReceiver {
    private static final String BOOT_CHANNEL_ID = "eq_boot_prompt";
    private static final int BOOT_NOTIF_ID = 2;

    @Override
    public void onReceive(Context context, Intent intent) {
        if (!Intent.ACTION_BOOT_COMPLETED.equals(intent.getAction())) {
            return;
        }
        SharedPreferences prefs = context.getSharedPreferences(
                EqSpec.PREFS, Context.MODE_PRIVATE);
        if (!prefs.getBoolean(EqSpec.KEY_ENABLED, true)) {
            return;
        }
        if (Build.VERSION.SDK_INT >= 35) {
            postResumeNotification(context);
            return;
        }
        Intent svc = new Intent(context, EqService.class);
        try {
            if (Build.VERSION.SDK_INT >= 26) {
                context.startForegroundService(svc);
            } else {
                context.startService(svc);
            }
        } catch (RuntimeException e) {
            postResumeNotification(context);
        }
    }

    private void postResumeNotification(Context context) {
        if (Build.VERSION.SDK_INT >= 33
                && context.checkSelfPermission(Manifest.permission.POST_NOTIFICATIONS)
                        != PackageManager.PERMISSION_GRANTED) {
            return;
        }
        NotificationManager nm = context.getSystemService(NotificationManager.class);
        if (nm == null) return;
        nm.createNotificationChannel(new NotificationChannel(
                BOOT_CHANNEL_ID, "Pudding EQ 起動案内",
                NotificationManager.IMPORTANCE_LOW));
        PendingIntent openApp = PendingIntent.getActivity(
                context, 0,
                new Intent(context, MainActivity.class)
                        .addFlags(Intent.FLAG_ACTIVITY_NEW_TASK | Intent.FLAG_ACTIVITY_CLEAR_TOP),
                PendingIntent.FLAG_UPDATE_CURRENT | PendingIntent.FLAG_IMMUTABLE);
        Notification n = new Notification.Builder(context, BOOT_CHANNEL_ID)
                .setSmallIcon(android.R.drawable.ic_media_play)
                .setContentTitle("Pudding EQ")
                .setContentText("端末再起動後：タップして EQ サービスを開始")
                .setContentIntent(openApp)
                .setAutoCancel(true)
                .build();
        nm.notify(BOOT_NOTIF_ID, n);
    }
}

