package my.get.wa;
import android.app.job.*;
import android.content.*;
import android.os.*;
import android.net.*;
import java.io.*;
import java.net.*;
import org.json.*;

public class Heartbeat extends JobService {
    static SharedPreferences prefs(Context c){return c.getSharedPreferences("wa",0);}
    static HttpURLConnection connect(String base,String path,String key)throws Exception{
        HttpURLConnection h=(HttpURLConnection)new URL(base+path).openConnection();
        h.setInstanceFollowRedirects(false);
        h.setReadTimeout(15000);h.setConnectTimeout(10000);
        h.setRequestProperty(path.equals("/gateway/pair")?"X-Pair-Key":"X-Device-Key",key);
        return h;
    }
    static JSONObject post(String base,String path,String key,JSONObject data)throws Exception{
        HttpURLConnection h=connect(base,"/gateway/"+path,key);
        try{
            h.setDoOutput(true);
            h.setRequestProperty("Content-Type","application/json");
            try(OutputStream o=h.getOutputStream()){o.write(data.toString().getBytes("UTF-8"));}
            if(h.getResponseCode()!=200)throw new IOException("HTTP "+h.getResponseCode());
            try(BufferedReader in=new BufferedReader(new InputStreamReader(h.getInputStream(),"UTF-8"))){
                String s=in.readLine();
                return "null".equals(s)?null:new JSONObject(s);
            }
        }finally{h.disconnect();}
    }
    static JSONObject pulse(Context c)throws Exception{
        SharedPreferences p=prefs(c);
        ConnectivityManager cm=c.getSystemService(ConnectivityManager.class);
        NetworkCapabilities n=cm.getNetworkCapabilities(cm.getActiveNetwork());
        String network=n==null?"unknown":n.hasTransport(NetworkCapabilities.TRANSPORT_WIFI)?"WiFi":
            n.hasTransport(NetworkCapabilities.TRANSPORT_CELLULAR)?"mobile":"other";
        int b=c.getSystemService(BatteryManager.class).getIntProperty(BatteryManager.BATTERY_PROPERTY_CAPACITY);
        JSONObject status=new JSONObject().put("network",network).put("battery",Math.max(-1,b));
        if (Build.VERSION.SDK_INT >= 27 && p.getBoolean("countEnabled",false) && p.contains("activeCount")
                && c.getSystemService(android.app.NotificationManager.class)
                .isNotificationListenerAccessGranted(new ComponentName(c,Signals.class))) {
            status.put("notifications",p.getInt("activeCount",0));
        }
        return post(p.getString("base",""),"heartbeat",p.getString("key",""),
            status);
    }
    public boolean onStartJob(JobParameters params){
        new Thread(()->{
            try{pulse(this);jobFinished(params,false);}
            catch(Exception e){jobFinished(params,true);}
        }).start();
        return true;
    }
    public boolean onStopJob(JobParameters p){return true;}
}
