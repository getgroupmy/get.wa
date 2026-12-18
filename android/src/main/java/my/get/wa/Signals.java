package my.get.wa;

import android.app.Notification;
import android.service.notification.NotificationListenerService;
import android.service.notification.StatusBarNotification;

/** Report only a count of active message notifications after explicit enrollment. */
public final class Signals extends NotificationListenerService {
    private void update() {
        if (!Heartbeat.prefs(this).getBoolean("countEnabled", false)) return;
        int count = 0;
        try {
            StatusBarNotification[] active = getActiveNotifications();
            if (active == null) return;
            for (StatusBarNotification item : active) {
                if (!"com.whatsapp.w4b".equals(item.getPackageName())) continue;
                Notification n = item.getNotification();
                if (Notification.CATEGORY_MESSAGE.equals(n.category)
                        && (n.flags & Notification.FLAG_GROUP_SUMMARY) == 0) count++;
            }
            Heartbeat.prefs(this).edit().putInt("activeCount", count).apply();
        } catch (SecurityException revoked) {
            onListenerDisconnected();
        }
    }
    @Override public void onListenerConnected() { update(); }
    @Override public void onNotificationPosted(StatusBarNotification item) {
        if ("com.whatsapp.w4b".equals(item.getPackageName())) update();
    }
    @Override public void onNotificationRemoved(StatusBarNotification item) {
        if ("com.whatsapp.w4b".equals(item.getPackageName())) update();
    }
    @Override public void onListenerDisconnected() {
        Heartbeat.prefs(this).edit().remove("activeCount").apply();
    }
}
