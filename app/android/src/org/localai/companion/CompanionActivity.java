package org.localai.companion;

import android.Manifest;
import android.app.*;
import android.content.*;
import android.content.pm.PackageManager;
import android.graphics.*;
import android.graphics.drawable.GradientDrawable;
import android.net.*;
import android.os.*;
import android.text.InputType;
import android.text.method.PasswordTransformationMethod;
import android.view.*;
import android.webkit.*;
import android.widget.*;
import java.io.*;
import java.net.DatagramSocket;
import java.net.ProtocolException;
import java.net.URLDecoder;
import java.nio.charset.StandardCharsets;
import java.util.*;
import java.util.concurrent.*;
import java.util.concurrent.atomic.AtomicBoolean;
import javax.net.ssl.SSLException;
import org.json.JSONObject;

/** Single-purpose client for a paired, private PC. No JavaScript-to-native bridge. */
public final class CompanionActivity extends Activity {
    private static final int PICK_PAIR=10, PICK_UPLOAD=11, PICK_SAVE=12, MICROPHONE=13;
    private static final int BG=0xff10151d, CARD=0xff1e2a36, TEXT=0xffeef4f7, MUTED=0xffb3c2cf, ACCENT=0xff74e1c1;
    private final ExecutorService io=Executors.newFixedThreadPool(4);
    private final AtomicBoolean pinging=new AtomicBoolean();
    private long lastTouch=-15000;
    private volatile int generation;
    private LinearLayout shell;
    private TextView status;
    private Pairing pairing;
    private volatile Loopback bridge;
    private WebView web;
    private PermissionRequest mic;
    private ValueCallback<Uri[]> chooser;
    private String savePath;
    private Loopback saveBridge;
    private boolean waiting;

    private int dp(int value) {return Math.round(value*getResources().getDisplayMetrics().density);}
    private LinearLayout stack() {
        LinearLayout l=new LinearLayout(this);
        l.setOrientation(LinearLayout.VERTICAL);
        return l;
    }
    private TextView label(String text,int size,int color) {
        TextView t=new TextView(this);
        t.setText(text);t.setTextColor(color);t.setTextSize(size);t.setLineSpacing(dp(2),1);
        return t;
    }
    private GradientDrawable rounded(int color,int radius) {
        GradientDrawable g=new GradientDrawable();g.setColor(color);g.setCornerRadius(dp(radius));return g;
    }
    private Button button(String text,boolean primary,View.OnClickListener action) {
        Button b=new Button(this);
        b.setAllCaps(false);b.setText(text);b.setTextSize(15);
        b.setTextColor(primary?BG:TEXT);b.setBackground(rounded(primary?ACCENT:CARD,14));
        b.setPadding(dp(16),dp(10),dp(16),dp(10));b.setOnClickListener(action);
        b.setMinHeight(dp(50));b.setStateListAnimator(null);
        return b;
    }
    private void add(LinearLayout parent,View child,int margin) {
        LinearLayout.LayoutParams lp=new LinearLayout.LayoutParams(-1,-2);lp.topMargin=dp(margin);parent.addView(child,lp);
    }
    private void toast(String message) {Toast.makeText(this,message,Toast.LENGTH_LONG).show();}
    private void confirm(String title,String message,String action,Runnable task) {
        new AlertDialog.Builder(this).setTitle(title).setMessage(message).setNegativeButton("Cancel",null)
           .setPositiveButton(action,(d,w)->task.run()).show();
    }
    @Override public void onCreate(Bundle state) {
        super.onCreate(state);
        shell=stack();shell.setBackgroundColor(BG);
        if (Build.VERSION.SDK_INT>=30) {
            getWindow().setDecorFitsSystemWindows(false);
            shell.setOnApplyWindowInsetsListener((view,insets)->{
                Insets bars=insets.getInsets(WindowInsets.Type.systemBars()|WindowInsets.Type.ime()|WindowInsets.Type.displayCutout());
                view.setPadding(bars.left,bars.top,bars.right,bars.bottom);return insets;
            });
        }
        setContentView(shell);
        if (Build.VERSION.SDK_INT>=33)
            getOnBackInvokedDispatcher().registerOnBackInvokedCallback(0,this::back);
        WebView.setWebContentsDebuggingEnabled(false);
        try {pairing=Pairing.load(this);}
        catch (Exception problem) {home("The saved pairing cannot be read. Import a fresh private file.");return;}
        if (pairing==null) home(""); else connect(false);
    }
    private void back() {
        if (web!=null) {
            if (web.canGoBack()) web.goBack(); else disconnectDialog();
        } else if (waiting) {generation++;home("Connection cancelled.");}
        else finish();
    }
    @Override public void onBackPressed(){back();}
    @Override protected void onPause(){if (web!=null) web.onPause();super.onPause();}
    @Override protected void onResume(){super.onResume();if(web!=null) web.onResume();}
    @Override protected void onDestroy() {
        generation++;closeBrowser();io.shutdownNow();super.onDestroy();
    }
    private void disconnectDialog() {
        confirm("Disconnect from this PC?","Unsaved drafts may be lost. The PC keeps running unless an app wake was verified.",
            "Disconnect",()->home("Disconnected. Your pairing is saved on this device."));
    }
    private void closeBrowser() {
        if (mic!=null) {mic.deny();mic=null;}
        if (chooser!=null) {chooser.onReceiveValue(null);chooser=null;}
        savePath=null;saveBridge=null;
        if (web!=null) {
            shell.removeView(web);web.stopLoading();web.destroy();web=null;
            android.webkit.CookieManager.getInstance().removeAllCookies(null);
            WebStorage.getInstance().deleteAllData();
        }
        Loopback old=bridge;bridge=null;
        if (old!=null) io.execute(old::close);
    }
    private void home(String message) {
        waiting=false;closeBrowser();shell.removeAllViews();
        ScrollView scroll=new ScrollView(this);
        scroll.setFillViewport(true);
        shell.addView(scroll,new LinearLayout.LayoutParams(-1,-1));
        LinearLayout page=stack();
        page.setPadding(dp(26),dp(36),dp(26),dp(30));
        scroll.addView(page,new ScrollView.LayoutParams(-1,-2));
        ImageView icon=new ImageView(this);icon.setImageResource(R.drawable.ic_local_ai);
        page.addView(icon,new LinearLayout.LayoutParams(dp(62),dp(62)));
        TextView title=label(pairing==null?"Pair your PC":"Hurghada",32,TEXT);
        title.setTypeface(Typeface.DEFAULT_BOLD);add(page,title,24);
        add(page,label(pairing==null?"Open your private chat workspace over Tailscale.":"Your private workspace",17,MUTED),4);
        if (pairing==null) {
            LinearLayout notes=stack();notes.setBackground(rounded(CARD,18));notes.setPadding(dp(20),dp(18),dp(20),dp(21));
            add(notes,label("1   Connect both devices to Tailscale.",15,TEXT),0);
            add(notes,label("2   Transfer the private pairing file from your PC to this device.",15,TEXT),16);
            add(notes,label("3   Open the file here, then remove the transfer copy.",15,TEXT),16);
            add(page,notes,28);
            add(page,button("Open pairing file",true,v->pickPair()),26);
            add(page,button("Paste pairing details",false,v->paste()),12);
            add(page,label("Treat pairing details like a password. Only use a file from your own PC.",14,MUTED),19);
        } else {
            TextView host=label(Uri.parse(pairing.pc.origin).getHost(),15,TEXT);
            host.setPadding(dp(18),dp(17),dp(18),dp(17));host.setBackground(rounded(CARD,15));add(page,host,22);
        }
        status=label(message,15,message.isEmpty()?MUTED:ACCENT);add(page,status,message.isEmpty()?0:22);
        if (pairing!=null) {
            add(page,button("Connect",true,v->connect(false)),22);
            if (pairing.relay!=null || !pairing.mac.isEmpty()) {
                add(page,button("Wake PC and connect",false,v->connect(true)),12);
                String route=pairing.relay!=null?"Wake uses your paired always-on relay.":"Wake works on your home Wi-Fi. A paired relay is needed away from home.";
                add(page,label(route+" A verified app wake allows shutdown after 20 idle minutes.",14,MUTED),16);
            }
            add(page,button("Replace pairing",false,v->pickPair()),26);
            TextView forget=label("Forget this PC",15,0xffffada9);
            forget.setGravity(Gravity.CENTER);forget.setPadding(0,dp(16),0,dp(16));forget.setOnClickListener(v->
                confirm("Forget this PC?","This removes the saved key from this device. Chats stay on the PC.","Forget",()->{
                    try {Pairing.forget(this);pairing=null;home("");} catch(Exception e){toast("Could not clear the pairing.");}
                }));
            add(page,forget,8);
        }
    }

    private void pickPair() {
        Intent i=new Intent(Intent.ACTION_OPEN_DOCUMENT).setType("*/*").addCategory(Intent.CATEGORY_OPENABLE);
        try {startActivityForResult(i,PICK_PAIR);} catch (ActivityNotFoundException e) {toast("A file picker is unavailable. Paste your pairing details instead.");}
    }
    private void paste() {
        EditText text=new EditText(this);
        text.setInputType(InputType.TYPE_CLASS_TEXT|InputType.TYPE_TEXT_VARIATION_PASSWORD|InputType.TYPE_TEXT_FLAG_NO_SUGGESTIONS);
        text.setImportantForAutofill(View.IMPORTANT_FOR_AUTOFILL_NO_EXCLUDE_DESCENDANTS);
        text.setTransformationMethod(PasswordTransformationMethod.getInstance());text.setHint("Private JSON");
        text.setSingleLine(true);text.setMaxLines(1);
        AlertDialog d=new AlertDialog.Builder(this).setTitle("Paste pairing details").setView(text)
            .setNegativeButton("Cancel",null).setPositiveButton("Review",(a,b)->review(text.getText().toString())).create();
        d.getWindow().addFlags(WindowManager.LayoutParams.FLAG_SECURE);d.show();
    }
    private void review(String json) {
        try {
            Pairing p=new Pairing(json.trim());
            String destinations=p.pc.origin+(p.relay==null?"":"\nWake relay   "+p.relay.origin);
            confirm("Trust this PC?",destinations+"\n\nCheck that this matches your PC. Pairing keys are encrypted on this device.",
                "Save and connect",()->{
                    try {p.save(this);pairing=p;connect(false);}
                    catch(Exception failure) {home("Android could not store the pairing key. Check your device security settings.");}
                });
        } catch(Exception invalid) {home("Invalid pairing file. Select the private JSON generated by your PC.");}
    }
    private void note(int current,String text) {
        runOnUiThread(()->{if (current==generation && waiting) status.setText(text);});
    }
    private static JSONObject request(String id,long time,String receipt) throws Exception {
        return new JSONObject().put("wake_id",id).put("wake_time",time).put("relay_receipt",receipt);
    }
    private static Transport.Reply session(Pairing p,JSONObject body) throws IOException {
        Transport.Reply r=p.pc.post("/mobile/session",body.toString());
        if (r.cookie.isEmpty()) throw new ProtocolException("No valid session.");
        return r;
    }
    private void wakeLan(Pairing p) throws IOException {
        ConnectivityManager manager=getSystemService(ConnectivityManager.class);
        for (Network network:manager.getAllNetworks()) {
            NetworkCapabilities caps=manager.getNetworkCapabilities(network);
            if (caps==null || !caps.hasTransport(NetworkCapabilities.TRANSPORT_WIFI)
                    || caps.hasTransport(NetworkCapabilities.TRANSPORT_VPN)) continue;
            try (DatagramSocket socket=new DatagramSocket()) {
                network.bindSocket(socket);
                Transport.sendWake(socket,p.mac,p.broadcast);return;
            }
        }
        throw new IOException("No direct Wi-Fi.");
    }
    private void connect(boolean wake) {
        final Pairing p=pairing;
        if (p==null) return;
        final int current=++generation;
        closeBrowser();shell.removeAllViews();waiting=true;
        LinearLayout page=stack();page.setGravity(Gravity.CENTER);page.setPadding(dp(30),dp(24),dp(30),dp(24));
        shell.addView(page,new LinearLayout.LayoutParams(-1,-1));
        ProgressBar spinner=new ProgressBar(this);page.addView(spinner,new LinearLayout.LayoutParams(dp(44),dp(44)));
        status=label("Connecting to your PC…",18,TEXT);status.setGravity(Gravity.CENTER);add(page,status,24);
        add(page,button("Cancel",false,v->{generation++;home("Connection cancelled.");}),28);
        io.execute(()->{
            String reason="PC unavailable. Check Tailscale and the PC’s power and network connection.";
            try {
                Transport.Reply reply;
                try {reply=session(p,request("",0,""));}
                catch (Transport.Rejected|SSLException|ProtocolException unsafe) {throw unsafe;}
                catch (IOException offline) {
                    if (!wake || current!=generation) throw offline;
                    String id=UUID.randomUUID().toString(), receipt="";
                    long stamp=System.currentTimeMillis()/1000;
                    if (p.relay!=null) {
                        reason="Wake relay unavailable. Make sure the relay is running and accessible through Tailscale.";
                        note(current,"Contacting your wake relay…");
                        String json=new JSONObject().put("wake_id",id).put("wake_time",stamp).toString();
                        receipt=new JSONObject(p.relay.post("/wake",json).body).getString("receipt");
                        if (receipt.isEmpty() || receipt.length()>4096) throw new IOException("Invalid receipt.");
                    } else {
                        reason="Local wake needs your home Wi-Fi. For remote wake, pair an always-on relay.";
                        wakeLan(p);
                    }
                    reason="Wake sent, but the PC did not respond. Check its wired connection and Wake-on-LAN settings.";
                    JSONObject claim=request(id,stamp,receipt);
                    long deadline=SystemClock.elapsedRealtime()+180000;
                    reply=null;
                    while (current==generation && SystemClock.elapsedRealtime()<deadline) {
                        note(current,"Wake sent. Waiting for the PC…\n"+Math.max(1,(deadline-SystemClock.elapsedRealtime())/1000)+" seconds remaining");
                        Thread.sleep(3000);
                        if (current!=generation) return;
                        try {reply=session(p,claim);break;}
                        catch (Transport.Rejected|SSLException|ProtocolException unsafe) {throw unsafe;}
                        catch (IOException unavailable) { /* Still starting. */ }
                    }
                    if (reply==null) throw new IOException("Wake timed out.");
                }
                boolean managed=new JSONObject(reply.body).optBoolean("auto_shutdown",false);
                if (current!=generation) return;
                Loopback upstream=new Loopback(p.pc,reply.cookie);
                runOnUiThread(()->{
                    if (current==generation && !isDestroyed()) openWorkspace(upstream,managed);
                    else upstream.close();
                });
                return;
            } catch (SSLException invalid) {
                reason="The PC or relay certificate could not be verified. Check the device clock and re-pair from the PC.";
            } catch (Transport.Rejected rejected) {
                reason=rejected.code==401 || rejected.code==403 ? "Pairing was refused. Import a fresh private pairing file."
                        : "Connection refused (HTTP "+rejected.code+"). Check the PC and relay services.";
            } catch (ProtocolException invalid) {reason="The endpoint did not return a valid mobile session.";}
              catch (Exception ignored) {}
            final String message=reason;
            runOnUiThread(()->{if(current==generation)home(message);});
        });
    }

    private boolean ours(Uri url) {
        Loopback b=bridge;
        return b!=null && url!=null && "http".equals(url.getScheme()) && "127.0.0.1".equals(url.getHost())
                && url.getUserInfo()==null && ("http://"+url.getEncodedAuthority()).equals(b.origin);
    }
    private void external(Uri uri) {
        if (!"https".equals(uri.getScheme()) && !"http".equals(uri.getScheme())) return;
        if (uri.getHost()==null || uri.getUserInfo()!=null || uri.getHost().equals("127.0.0.1")) return;
        confirm("Open in your browser?",uri.getHost()+" will receive the address you selected.","Open",()->{
            try {startActivity(new Intent(Intent.ACTION_VIEW,uri).addCategory(Intent.CATEGORY_BROWSABLE));}
            catch(ActivityNotFoundException e){toast("No web browser found.");}
        });
    }
    private void openWorkspace(Loopback upstream,boolean managed) {
        waiting=false;bridge=upstream;lastTouch=SystemClock.elapsedRealtime()-15000;
        shell.removeAllViews();
        LinearLayout bar=new LinearLayout(this);bar.setGravity(Gravity.CENTER_VERTICAL);bar.setPadding(dp(15),0,dp(6),0);
        TextView badge=label(managed?"●  20 min idle shutdown":"●  Connected",13,ACCENT);
        bar.addView(badge,new LinearLayout.LayoutParams(0,-2,1));
        TextView exit=label("Disconnect",14,TEXT);exit.setPadding(dp(12),dp(12),dp(12),dp(12));exit.setOnClickListener(v->disconnectDialog());
        bar.addView(exit);shell.addView(bar,new LinearLayout.LayoutParams(-1,dp(46)));
        web=new WebView(this);web.setBackgroundColor(0xff212121);
        shell.addView(web,new LinearLayout.LayoutParams(-1,0,1));
        WebSettings settings=web.getSettings();
        settings.setAllowFileAccess(false);settings.setAllowContentAccess(false);settings.setGeolocationEnabled(false);
        settings.setMixedContentMode(WebSettings.MIXED_CONTENT_NEVER_ALLOW);
        settings.setJavaScriptEnabled(true);settings.setDomStorageEnabled(true);settings.setCacheMode(WebSettings.LOAD_NO_CACHE);
        settings.setJavaScriptCanOpenWindowsAutomatically(false);settings.setSupportMultipleWindows(false);
        settings.setMediaPlaybackRequiresUserGesture(false);
        android.webkit.CookieManager cookies=android.webkit.CookieManager.getInstance();
        cookies.setAcceptCookie(true);cookies.setAcceptThirdPartyCookies(web,false);
        web.setWebViewClient(new WebViewClient() {
            @Override public boolean shouldOverrideUrlLoading(WebView w,WebResourceRequest r) {
                if (ours(r.getUrl())) return false;
                if (r.isForMainFrame() && r.hasGesture()) external(r.getUrl());
                return true;
            }
            @Override public WebResourceResponse shouldInterceptRequest(WebView w,WebResourceRequest r) {
                if (ours(r.getUrl())) return null;
                return new WebResourceResponse("text/plain","utf-8",403,"Blocked",Collections.emptyMap(),new ByteArrayInputStream(new byte[0]));
            }
            @Override public void onReceivedError(WebView w,WebResourceRequest r,WebResourceError e) {
                if (r.isForMainFrame() && web==w) home("Connection lost. Reconnect to your PC.");
            }
            @Override public void onReceivedHttpError(WebView w,WebResourceRequest r,WebResourceResponse e) {
                if (web==w && (r.isForMainFrame() || (r.getUrl().getPath().startsWith("/api/")
                        && (e.getStatusCode()==401 || e.getStatusCode()==403))))
                    w.post(()->{if (web==w) home("The session ended. Reconnect to your PC.");});
            }
        });
        web.setWebChromeClient(new WebChromeClient(){
            @Override public boolean onShowFileChooser(WebView view,ValueCallback<Uri[]> callback,FileChooserParams params) {
                if (web!=view || !ours(Uri.parse(view.getUrl()))) return false;
                if (chooser!=null) chooser.onReceiveValue(null);
                chooser=callback;
                Intent i=new Intent(Intent.ACTION_OPEN_DOCUMENT).setType("*/*").addCategory(Intent.CATEGORY_OPENABLE)
                    .putExtra(Intent.EXTRA_ALLOW_MULTIPLE,params.getMode()==FileChooserParams.MODE_OPEN_MULTIPLE);
                try {startActivityForResult(i,PICK_UPLOAD);}
                catch(ActivityNotFoundException e){chooser=null;callback.onReceiveValue(null);toast("No file picker found.");}
                return true;
            }
            @Override public void onPermissionRequest(PermissionRequest r) {
                if (!ours(r.getOrigin()) || !Arrays.asList(r.getResources()).contains(PermissionRequest.RESOURCE_AUDIO_CAPTURE)
                        || mic!=null || !hasWindowFocus()) {r.deny();return;}
                if (checkSelfPermission(Manifest.permission.RECORD_AUDIO)==PackageManager.PERMISSION_GRANTED)
                    r.grant(new String[]{PermissionRequest.RESOURCE_AUDIO_CAPTURE});
                else {mic=r;requestPermissions(new String[]{Manifest.permission.RECORD_AUDIO},MICROPHONE);}
            }
            @Override public void onPermissionRequestCanceled(PermissionRequest r){if(mic==r)mic=null;}
        });
        web.setDownloadListener((url,ua,disposition,mime,length)->{
            Uri u=Uri.parse(url);
            if (!ours(u) || !"/file".equals(u.getPath()) || u.getEncodedQuery()==null || savePath!=null) return;
            String name=URLUtil.guessFileName(url,disposition,mime);
            if (disposition!=null && disposition.contains("filename*=UTF-8''")) {
                try {name=URLDecoder.decode(disposition.split("filename\\*=UTF-8''",2)[1],"UTF-8");}
                catch(Exception ignored) {}
            }
            name=name.replaceAll("[/\\\\\\p{Cntrl}]","_");
            savePath="/file?"+u.getEncodedQuery();saveBridge=upstream;
            Intent i=new Intent(Intent.ACTION_CREATE_DOCUMENT).setType("application/octet-stream")
                .addCategory(Intent.CATEGORY_OPENABLE).putExtra(Intent.EXTRA_TITLE,name);
            try {startActivityForResult(i,PICK_SAVE);}
            catch(ActivityNotFoundException e){savePath=null;saveBridge=null;toast("No document provider found.");}
        });
        cookies.setCookie(upstream.origin+"/",upstream.browserCookie+"; HttpOnly; SameSite=Strict; Path=/",ok->{
            if (upstream!=bridge || web==null) return;
            if (ok) web.loadUrl(upstream.origin+"/");else home("Android WebView refused the private session.");
        });
    }
    @Override public boolean dispatchTouchEvent(MotionEvent event) {
        final Loopback current=bridge;
        long tick=SystemClock.elapsedRealtime();
        if (event.getActionMasked()==MotionEvent.ACTION_DOWN && current!=null && tick-lastTouch>=15000
                && pinging.compareAndSet(false,true)) {
            lastTouch=tick;
            io.execute(()->{try {current.activity();} catch (IOException ignored) {} finally {pinging.set(false);}});
        }
        return super.dispatchTouchEvent(event);
    }
    @Override public void onRequestPermissionsResult(int code,String[] names,int[] grants) {
        super.onRequestPermissionsResult(code,names,grants);
        if (code==MICROPHONE && mic!=null) {
            PermissionRequest r=mic;mic=null;
            if (grants.length>0 && grants[0]==PackageManager.PERMISSION_GRANTED && ours(r.getOrigin()))
                r.grant(new String[]{PermissionRequest.RESOURCE_AUDIO_CAPTURE});
            else r.deny();
        }
    }
    private static boolean content(Uri uri){return uri!=null && "content".equals(uri.getScheme());}
    @Override protected void onActivityResult(int request,int result,Intent data) {
        super.onActivityResult(request,result,data);
        Uri uri=result==RESULT_OK && data!=null ? data.getData() : null;
        if (request==PICK_PAIR && content(uri)) {
            io.execute(()->{
                try (InputStream in=getContentResolver().openInputStream(uri)) {
                    String json=new String(Transport.read(in,16384),StandardCharsets.UTF_8);
                    runOnUiThread(()->{if(!isDestroyed())review(json);});
                } catch(Exception e) {runOnUiThread(()->toast("Could not read the pairing file."));}
            });
        } else if (request==PICK_UPLOAD && chooser!=null) {
            ArrayList<Uri> files=new ArrayList<>();
            if (result==RESULT_OK && data!=null && data.getClipData()!=null) {
                ClipData clip=data.getClipData();
                for(int n=0;n<Math.min(clip.getItemCount(),24);n++) {
                    Uri item=clip.getItemAt(n).getUri();if (content(item)) files.add(item);
                }
            } else if(content(uri)) files.add(uri);
            ValueCallback<Uri[]> cb=chooser;chooser=null;cb.onReceiveValue(files.isEmpty()?null:files.toArray(new Uri[0]));
        } else if(request==PICK_SAVE) {
            String path=savePath;Loopback selected=saveBridge;savePath=null;saveBridge=null;
            if (path==null || !content(uri) || selected!=bridge) return;
            io.execute(()->{
                boolean success=false;
                try(OutputStream target=getContentResolver().openOutputStream(uri,"w")) {
                    selected.download(path,target);success=true;
                } catch(Exception ignored) {}
                String resultText=success?"Download saved.":"The download failed. Reconnect and try again.";
                runOnUiThread(()->toast(resultText));
            });
        }
    }
}
