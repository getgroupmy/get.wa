package my.get.wa;

import android.app.Notification;
import android.service.notification.NotificationListenerService;
import android.service.notification.StatusBarNotification;

/** Count-only heartbeat and foreground review of explicitly selected business previews. */
public final class Signals extends NotificationListenerService {
    // Only requested from the visible review screen. No text is kept by the listener.
    private static volatile Signals connected;
    static java.util.ArrayList<org.json.JSONObject> review() throws Exception {
        Signals service=connected;
        if(service==null)throw new IllegalStateException();
        java.util.ArrayList<org.json.JSONObject> rows=new java.util.ArrayList<>();
        StatusBarNotification[] active=service.getActiveNotifications();
        if(active==null)return rows;
        for(StatusBarNotification item:active){
            if(!"com.whatsapp.w4b".equals(item.getPackageName()))continue;
            Notification n=item.getNotification();
            if(!Notification.CATEGORY_MESSAGE.equals(n.category)
                    ||(n.flags & Notification.FLAG_GROUP_SUMMARY)!=0)continue;
            CharSequence name=n.extras.getCharSequence(Notification.EXTRA_TITLE);
            if(name==null||name.length()==0||name.length()>128)continue;
            android.os.Parcelable[] entries=n.extras.getParcelableArray(Notification.EXTRA_MESSAGES);
            if(android.os.Build.VERSION.SDK_INT>=30 && entries!=null && entries.length>0){
                for(Notification.MessagingStyle.Message m:Notification.MessagingStyle.Message.getMessagesFromBundleArray(entries)){
                    if(m.getSenderPerson()==null)continue;
                    preview(rows,name,m.getText(),m.getTimestamp());
                }
            }else{
                preview(rows,name,n.extras.getCharSequence(Notification.EXTRA_TEXT),item.getPostTime());
            }
        }
        return rows;
    }
    private static void preview(java.util.ArrayList<org.json.JSONObject> rows,CharSequence name,
                                CharSequence text,long timestamp)throws org.json.JSONException{
        if(text==null||text.length()==0||text.length()>4096||timestamp<=0)return;
        rows.add(new org.json.JSONObject().put("sender",name.toString()).put("text",text.toString())
                .put("timestamp",timestamp));
    }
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
    @Override public void onListenerConnected() { connected=this; update(); }
    @Override public void onNotificationPosted(StatusBarNotification item) {
        if ("com.whatsapp.w4b".equals(item.getPackageName())) update();
    }
    @Override public void onNotificationRemoved(StatusBarNotification item) {
        if ("com.whatsapp.w4b".equals(item.getPackageName())) update();
    }
    @Override public void onListenerDisconnected() {
        if(connected==this)connected=null;
        Heartbeat.prefs(this).edit().remove("activeCount").apply();
    }
}
