package org.localai.companion;

import java.io.*;
import java.net.*;
import java.nio.charset.StandardCharsets;
import java.security.MessageDigest;
import java.util.*;
import java.util.concurrent.*;
import javax.net.ssl.HttpsURLConnection;

/**
 * Minimal, same-origin WebView adapter. It accepts a single request per connection,
 * never forwards arbitrary headers, and never exposes the PC session to the page.
 * The upstream is fixed at pairing time, including on redirects (which are rejected).
 */
final class Loopback implements Closeable {
    private final ServerSocket server;
    private final Transport remote;
    private final String session;
    private final ThreadPoolExecutor workers = new ThreadPoolExecutor(1,8,15,TimeUnit.SECONDS,
        new SynchronousQueue<Runnable>(),r -> {Thread t = new Thread(r,"workspace-transfer");t.setDaemon(true);return t;});
    private final Set<Socket> clients=ConcurrentHashMap.newKeySet();
    private final Set<HttpsURLConnection> pending=ConcurrentHashMap.newKeySet();
    final String origin;
    final String browserCookie;
    private final String host;
    private static final Set<String> RESPONSE_HEADERS = new HashSet<>(Arrays.asList(
        "Content-Type","Content-Disposition","Content-Security-Policy","Permissions-Policy","X-Frame-Options",
        "Accept-Ranges","Content-Range"));
    private static final Set<String> ASSETS = new HashSet<>(Arrays.asList("/","/logo.svg","/ui.js","/ui.css","/ready"));

    Loopback(Transport remote, String session) throws IOException {
        if (!session.startsWith("localai_mobile=")) throw new IOException("Missing mobile session.");
        this.remote=remote;
        this.session=session;
        server=new ServerSocket(0,12,InetAddress.getByName("127.0.0.1"));
        host="127.0.0.1:"+server.getLocalPort();
        origin="http://"+host;
        browserCookie="ai_"+server.getLocalPort()+"="+Transport.randomHex();
        Thread thread=new Thread(this::listen,"workspace-loopback");
        thread.setDaemon(true);
        thread.start();
    }

    private void listen() {
        while (!server.isClosed()) {
            try {
                Socket s=server.accept();
                s.setSoTimeout(20000);
                clients.add(s);
                try {workers.execute(() -> serve(s));}
                catch (RejectedExecutionException e) {clients.remove(s);s.close();}
            } catch (IOException ignored) {if (server.isClosed()) return;}
        }
    }

    private boolean authorized(String cookies) {
        if (cookies==null) return false;
        byte[] expected=browserCookie.getBytes(StandardCharsets.US_ASCII);
        for (String cookie:cookies.split(";"))
            if (MessageDigest.isEqual(expected,cookie.trim().getBytes(StandardCharsets.US_ASCII))) return true;
        return false;
    }

    private static String line(InputStream in) throws IOException {
        ByteArrayOutputStream data=new ByteArrayOutputStream();
        while (data.size()<16384) {
            int c=in.read();
            if (c==-1) throw new EOFException();
            if (c=='\r') {
                if (in.read()!='\n') throw new IOException("Invalid line ending.");
                return data.toString("US-ASCII");
            }
            if (c<32 || c>126) throw new IOException("Invalid HTTP header.");
            data.write(c);
        }
        throw new IOException("Header too long.");
    }
    private static void reply(OutputStream out,int status) throws IOException {
        out.write(("HTTP/1.1 "+status+" Error\r\nConnection: close\r\nCache-Control: no-store\r\nContent-Length: 0\r\n\r\n")
            .getBytes(StandardCharsets.US_ASCII));
        out.flush();
    }
    private static boolean file(String path) {
        return path.startsWith("/file?") && path.indexOf('#')<0 && path.indexOf('\\')<0;
    }
    private HttpsURLConnection connect(String path, String method) throws IOException {
        HttpsURLConnection c = remote.open(path,method,400);
        c.setRequestProperty("Cookie",session);
        pending.add(c);
        if (server.isClosed()) {finished(c); throw new IOException("Disconnected.");}
        return c;
    }
    private void finished(HttpsURLConnection c) {
        pending.remove(c);
        c.disconnect();
    }

    private void serve(Socket s) {
        try (Socket client=s) {
            InputStream in=new BufferedInputStream(client.getInputStream(),65536);
            OutputStream out=client.getOutputStream();
            String[] request=line(in).split(" ",-1);
            if (request.length!=3 || !request[2].equals("HTTP/1.1")) {reply(out,400);return;}
            String method=request[0], path=request[1];
            Map<String,String> headers=new HashMap<>();
            int total=0;
            for (;;) {
                String h=line(in);
                if (h.isEmpty()) break;
                int split=h.indexOf(':');
                total+=h.length();
                if (split<1 || total>32768 || headers.size()>=80) {reply(out,400); return;}
                String key=h.substring(0,split).toLowerCase(Locale.ROOT);
                if (!key.matches("[a-z0-9-]+") || headers.put(key,h.substring(split+1).trim())!=null) {
                    reply(out,400);return;
                }
            }
            boolean post=method.equals("POST");
            boolean head=method.equals("HEAD") && file(path);
            if (!host.equals(headers.get("host")) || !authorized(headers.get("cookie"))
                    || headers.containsKey("transfer-encoding")
                    || (headers.containsKey("origin") && !origin.equals(headers.get("origin")))
                    || (post && (!origin.equals(headers.get("origin")) || !"desktop".equals(headers.get("x-local-ai"))))
                    || (post ? !path.matches("/api/[a-z_]{1,48}") || path.equals("/api/login")
                         : !head && (!method.equals("GET") || !(ASSETS.contains(path) || file(path))))) {
                reply(out,403);return;
            }
            String length=headers.getOrDefault("content-length",post ? "" : "0");
            if (!length.matches("[0-9]{1,11}")) {reply(out,411);return;}
            long size=Long.parseLong(length);
            long limit=path.equals("/api/import") ? 16L*1024*1024*1024 : 128L*1024*1024;
            if (size>limit || (!post && size!=0)) {reply(out,413);return;}
            // Only a single HTTP byte range may cross the bridge. The server checks the file size.
            String range=method.equals("GET") && file(path) && !headers.containsKey("if-range")
                ? headers.get("range") : null;
            if (range!=null && !range.matches("(?i)bytes=(?:[0-9]{1,20}-[0-9]{0,20}|-[0-9]{1,20})")) {
                reply(out,400);return;
            }
            HttpsURLConnection c=connect(path,method);
            boolean sent=false;
            try {
                if (range!=null) c.setRequestProperty("Range",range);
                if (post) {
                    c.setRequestProperty("Content-Type",headers.getOrDefault("content-type","application/json"));
                    if (headers.containsKey("x-name")) c.setRequestProperty("X-Name",headers.get("x-name"));
                    c.setDoOutput(true);
                    c.setFixedLengthStreamingMode(size);
                    try (OutputStream upstream=c.getOutputStream()) {Transport.copy(in,upstream,size);}
                }
                int status=c.getResponseCode();
                if (status<200 || status>599 || (status>=300 && status<400)) {reply(out,502);return;}
                StringBuilder h=new StringBuilder("HTTP/1.1 "+status+" Response\r\nConnection: close\r\n"+
                    "Cache-Control: no-store\r\nX-Content-Type-Options: nosniff\r\nReferrer-Policy: no-referrer\r\n");
                for (String key:RESPONSE_HEADERS) {
                    String v=c.getHeaderField(key);
                    if (v!=null && !v.contains("\r") && !v.contains("\n")) h.append(key).append(": ").append(v).append("\r\n");
                }
                long bytes=c.getContentLengthLong();
                if (bytes>=0) h.append("Content-Length: ").append(bytes).append("\r\n");
                out.write(h.append("\r\n").toString().getBytes(StandardCharsets.ISO_8859_1));
                sent=true;
                if (head) {out.flush();return;}
                try (InputStream response=status>=400 ? c.getErrorStream() : c.getInputStream()) {
                    if (response!=null) Transport.copy(response,out,bytes);
                }
                out.flush();
            } catch (IOException transfer) {
                if (!sent) reply(out,502);
            } finally {finished(c);}
        } catch (IOException ignored) {
            // Client went away or a malformed request was closed. Never log credentials.
        } finally {clients.remove(s);}
    }

    void activity() throws IOException {
        HttpsURLConnection c=connect("/mobile/activity","POST");
        try {
            c.setDoOutput(true);
            c.setFixedLengthStreamingMode(2);
            c.setRequestProperty("Content-Type","application/json");
            try (OutputStream out=c.getOutputStream()) {out.write(new byte[]{123,125});}
            if (c.getResponseCode()/100!=2) throw new Transport.Rejected(c.getResponseCode());
            try (InputStream in=c.getInputStream()) {Transport.read(in,65536);}
        } finally {finished(c);}
    }

    void download(String path, OutputStream target) throws IOException {
        if (!file(path)) throw new IOException("Invalid file path.");
        HttpsURLConnection c=connect(path,"GET");
        try {
            if (c.getResponseCode()!=200) throw new Transport.Rejected(c.getResponseCode());
            try (InputStream in=c.getInputStream()) {Transport.copy(in,target,c.getContentLengthLong());}
        } finally {finished(c);}
    }

    public void close() {
        try {server.close();} catch (IOException ignored) {}
        for (Socket s:clients) try {s.close();} catch (IOException ignored) {}
        workers.shutdownNow();
        for (HttpsURLConnection c:pending) c.disconnect();
    }
}
