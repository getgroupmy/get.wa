package my.get.wa;
import android.app.*;
import android.app.job.*;
import android.os.*;
import android.content.*;
import android.net.Uri;
import android.widget.*;
import android.view.*;
import androidx.core.content.FileProvider;
import com.google.zxing.integration.android.*;
import java.io.*;
import java.net.*;
import java.util.concurrent.*;
import org.json.*;

public class Main extends Activity {
    SharedPreferences prefs;
    LinearLayout page;
    TextView note;
    String base,key;
    JSONObject current;
    long expires;
    boolean busy;
    ExecutorService executor=Executors.newSingleThreadExecutor();
    interface Task {void run()throws Exception;}
    void work(Task task){
        if(busy)return;
        busy=true;note.setText("Working…");
        executor.execute(()->{
            try{task.run();}
            catch(Exception e){runOnUiThread(()->note.setText("Request failed. Check connection, access and expiry."));}
            finally{runOnUiThread(()->busy=false);}
        });
    }
    TextView label(String s){
        TextView t=new TextView(this);t.setText(s);t.setTextSize(18);t.setPadding(8,20,8,20);page.addView(t);return t;
    }
    void button(String name,View.OnClickListener f){
        Button b=new Button(this);b.setText(name);b.setOnClickListener(f);page.addView(b);
    }
    public void onCreate(Bundle b){
        super.onCreate(b);
        getWindow().addFlags(WindowManager.LayoutParams.FLAG_SECURE);
        prefs=Heartbeat.prefs(this);
        ScrollView scroll=new ScrollView(this);page=new LinearLayout(this);
        page.setOrientation(LinearLayout.VERTICAL);page.setPadding(40,90,40,40);
        scroll.addView(page);setContentView(scroll);render();
        if(!key.isEmpty())check();
    }
    void render(){
        page.removeAllViews();
        base=prefs.getString("base","");key=prefs.getString("key","");
        label("GET.WA").setTextSize(30);
        note=label(base);
        if(key.isEmpty()){
            button("Scan pairing QR",v->new IntentIntegrator(this).setDesiredBarcodeFormats(IntentIntegrator.QR_CODE).initiateScan());
            return;
        }
        if(current==null){
            button("Claim next or resume",v->work(()->{
                long start=SystemClock.elapsedRealtime();
                JSONObject msg=Heartbeat.post(base,"claim",key,new JSONObject());
                runOnUiThread(()->{
                    if(msg==null){note.setText("Queue empty");return;}
                    current=msg;expires=start+(long)(1000*msg.optDouble("remaining",0));render();
                });
            }));
            button("Check for updates",v->check());
            boolean enabled=prefs.getBoolean("countEnabled",false);
            button(enabled?"Stop sharing notification count":"Share notification count",v->{
                new AlertDialog.Builder(this).setMessage(enabled?
                    "Stop sharing counts? Also revoke GET.WA notification access in Android settings.":
                    "Android notification access covers all apps. GET.WA reports only the number of active WhatsApp Business message notifications to your server at heartbeat. It does not send names or message text. Enable only on a dedicated phone.")
                    .setNegativeButton("Cancel",null).setPositiveButton("Open settings",(dialog,which)->{
                        prefs.edit().putBoolean("countEnabled",!enabled).remove("activeCount").apply();
                        render();
                        try {startActivity(new Intent(android.provider.Settings.ACTION_NOTIFICATION_LISTENER_SETTINGS));}
                        catch(ActivityNotFoundException e){note.setText("Notification settings unavailable");}
                    }).show();
            });
        }else{
            label(current.optString("to")+"\n"+current.optString("body"));
            label("Check chat history before retrying. Tap Send in WhatsApp, then return to record the outcome.");
            button("Open WhatsApp Business",v->{
                if(busy)return;
                if(SystemClock.elapsedRealtime()>=expires){current=null;render();note.setText("Expired");return;}
                Uri uri=Uri.parse("https://wa.me/"+current.optString("to").substring(1)).buildUpon()
                    .appendQueryParameter("text",current.optString("body")).build();
                try{startActivity(new Intent(Intent.ACTION_VIEW,uri).setPackage("com.whatsapp.w4b"));}
                catch(ActivityNotFoundException e){note.setText("Install WhatsApp Business first");}
            });
            for(String state:new String[]{"operator_confirmed","skipped","uncertain"}){
                button(state.replace('_',' '),v->work(()->{
                    Heartbeat.post(base,"report",key,new JSONObject().put("id",current.getString("id")).put("outcome",state));
                    runOnUiThread(()->{current=null;render();note.setText("Recorded");});
                }));
            }
            button("Back without reporting",v->{if(!busy){current=null;render();}});
        }
    }
    protected void onActivityResult(int request,int result,Intent data){
        super.onActivityResult(request,result,data);
        IntentResult scan=IntentIntegrator.parseActivityResult(request,result,data);
        if(scan==null||scan.getContents()==null)return;
        String raw=scan.getContents();
        if(!raw.matches("https://[A-Za-z0-9.:-]+#[a-f0-9]{64}")){note.setText("Invalid QR");return;}
        String[] parts=raw.split("#");
        new AlertDialog.Builder(this).setMessage("Pair with "+parts[0]+"?").setNegativeButton("Cancel",null)
        .setPositiveButton("Pair",(d,i)->work(()->{
            JSONObject r=Heartbeat.post(parts[0],"pair",parts[1],new JSONObject());
            prefs.edit().putString("base",parts[0]).putString("key",r.getString("key")).commit();
            getSystemService(JobScheduler.class).schedule(new JobInfo.Builder(42,new ComponentName(this,Heartbeat.class))
                .setRequiredNetworkType(JobInfo.NETWORK_TYPE_ANY).setPeriodic(15*60*1000L).setPersisted(true).build());
            runOnUiThread(this::render);Heartbeat.pulse(this);
        })).show();
    }
    void check(){
        work(()->{
            JSONObject r=Heartbeat.pulse(this);
            int code=getPackageManager().getPackageInfo(getPackageName(),0).versionCode;
            runOnUiThread(()->{
                note.setText(base+" · Server "+r.optString("version")+" · Build "+code);
                if(r.optInt("apk",0)>code && !getPackageName().endsWith(".debug"))
                    new AlertDialog.Builder(this).setMessage("Install newer GET.WA build?").setNegativeButton("Later",null)
                    .setPositiveButton("Download",(d,i)->work(this::install)).show();
            });
        });
    }
    void install()throws Exception{
        File dir=new File(getCacheDir(),"updates");dir.mkdirs();
        File apk=new File(dir,"wa.apk");
        HttpURLConnection h=Heartbeat.connect(base,"/app",key);
        try(InputStream in=h.getInputStream();FileOutputStream out=new FileOutputStream(apk)){
            byte[] buf=new byte[8192];int n;
            while((n=in.read(buf))!=-1)out.write(buf,0,n);
        }finally{h.disconnect();}
        android.content.pm.PackageInfo info=getPackageManager().getPackageArchiveInfo(apk.getPath(),0);
        if(info==null||!getPackageName().equals(info.packageName))throw new IOException();
        Uri uri=FileProvider.getUriForFile(this,getPackageName()+".files",apk);
        runOnUiThread(()->{
            try{startActivity(new Intent(Intent.ACTION_VIEW).setDataAndType(uri,"application/vnd.android.package-archive")
                .addFlags(Intent.FLAG_GRANT_READ_URI_PERMISSION));}
            catch(ActivityNotFoundException e){note.setText("Installer unavailable");}
        });
    }
}
