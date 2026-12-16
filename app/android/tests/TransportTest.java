package org.localai.companion;

import java.io.*;
import java.net.*;
import java.nio.charset.StandardCharsets;
import java.nio.file.Files;
import java.nio.file.Path;
import java.util.Arrays;
import javax.net.ssl.HttpsURLConnection;
import javax.net.ssl.SSLException;

/** Run on a desktop JVM. Optional arguments exercise a synthetic TLS gateway fixture. */
public class TransportTest {
    private static void require(boolean value,String what) {
        if (!value) throw new AssertionError(what);
    }
    private static String request(Loopback app,String route,String cookie,String origin,String body) throws IOException {
        return request(app,route,cookie,origin,body,body==null ? "GET" : "POST","");
    }
    private static String request(Loopback app,String route,String cookie,String origin,String body,
                                  String method,String headers) throws IOException {
        URL local = new URL(app.origin);
        try (Socket s=new Socket(local.getHost(),local.getPort())) {
            s.setSoTimeout(10000);
            String content=method+" "+route+" HTTP/1.1\r\nHost: "+local.getAuthority()
                +"\r\nCookie: "+cookie+"\r\nOrigin: "+origin+"\r\nX-Local-AI: desktop\r\n"+headers
                +(body==null?"":"Content-Type: application/json\r\nContent-Length: "+body.length()+"\r\n")+"\r\n"
                +(body==null?"":body);
            s.getOutputStream().write(content.getBytes(StandardCharsets.US_ASCII));
            return new String(Transport.read(s.getInputStream(),65536),StandardCharsets.UTF_8);
        }
    }
    /** In-memory upstream, installed only in the standalone no-network test process. */
    private static void videoRanges() throws Exception {
        URL.setURLStreamHandlerFactory(protocol -> !protocol.equals("https") ? null : new URLStreamHandler(){
            protected URLConnection openConnection(URL u) {return openConnection(u,Proxy.NO_PROXY);}
            protected URLConnection openConnection(URL u,Proxy p) {
                return new HttpsURLConnection(u) {
                    public void connect() {}
                    public void disconnect() {}
                    public boolean usingProxy() {return false;}
                    public String getCipherSuite() {return "fixture";}
                    public java.security.cert.Certificate[] getLocalCertificates() {return null;}
                    public java.security.cert.Certificate[] getServerCertificates() {return null;}
                    public int getResponseCode() {
                        require("localai_mobile=fixture".equals(getRequestProperty("Cookie")),"private session");
                        require(getRequestProperty("Authorization")==null,"unapproved header");
                        String range=getRequestProperty("Range");
                        if (range==null) return 200;
                        if (range.equals("bytes=99-")) return 416;
                        require(range.equals("bytes=2-4"),"range forwarded");
                        return 206;
                    }
                    public long getContentLengthLong() {return getResponseCode()==206 ? 3 : getResponseCode()==416 ? 0 : 6;}
                    public String getHeaderField(String name) {
                        if (name.equals("Content-Type")) return "video/mp4";
                        if (name.equals("Accept-Ranges")) return "bytes";
                        if (name.equals("Content-Range") && getResponseCode()==206) return "bytes 2-4/6";
                        if (name.equals("Content-Range") && getResponseCode()==416) return "bytes */6";
                        return null;
                    }
                    public InputStream getInputStream() {
                        require(!getRequestMethod().equals("HEAD"),"HEAD must not read video data");
                        return new ByteArrayInputStream((getResponseCode()==206 ? "cde" : "abcdef").getBytes(StandardCharsets.US_ASCII));
                    }
                };
            }
        });
        Transport upstream=new Transport("https://fixture.ts.net",Transport.randomHex(),"");
        try (Loopback b=new Loopback(upstream,"localai_mobile=fixture")) {
            String route="/file?id=sample&video=1";
            String ok=request(b,route,b.browserCookie,b.origin,null,"GET","Range: bytes=2-4\r\nAuthorization: forged\r\n");
            require(ok.contains("206 Response") && ok.contains("Content-Range: bytes 2-4/6")
                && ok.contains("Accept-Ranges: bytes") && ok.contains("Content-Length: 3") && ok.endsWith("\r\n\r\ncde"),"video seek");
            String rejected=request(b,route,b.browserCookie,b.origin,null,"GET","Range: bytes=99-\r\n");
            require(rejected.contains("416 Response") && rejected.contains("Content-Range: bytes */6"),"unsatisfiable seek");
            require(request(b,route,b.browserCookie,b.origin,null,"GET","Range: bytes=0-1,4-5\r\n").contains("400 Error"),"multiple ranges");
            require(request(b,route,"bad",b.origin,null,"GET","Range: bytes=2-4\r\n").contains("403 Error"),"private video");
            String head=request(b,route,b.browserCookie,b.origin,null,"HEAD","");
            require(head.contains("200 Response") && head.contains("Content-Length: 6") && head.endsWith("\r\n\r\n"),"video HEAD");
            require(request(b,"/api/state",b.browserCookie,b.origin,null,"HEAD","").contains("403 Error"),"HEAD path restriction");
        }
        System.out.println("PASS: authenticated video headers, byte ranges, errors and HEAD");
    }
    public static void main(String[] args) throws Exception {
        byte[] packet=Transport.packet("02:01:02:03:04:05");
        require(packet.length==102,"magic packet length");
        for (int i=0;i<6;i++) require((packet[i]&255)==255,"magic header");
        for (int i=0;i<16;i++) require(Arrays.equals(Arrays.copyOfRange(packet,6+i*6,12+i*6),
            new byte[]{2,1,2,3,4,5}),"MAC repetitions");
        for (String invalid:new String[]{"00:00:00:00:00:00","FF:FF:FF:FF:FF:FF","bad"}) {
            try {Transport.packet(invalid);throw new AssertionError("invalid MAC");}catch(IllegalArgumentException expected){}
        }
        for (String invalid:new String[]{"http://10.2.3.4","https://192.168.3.2/callback","https://u@10.0.0.8",
                 "https://notprivate.example","https://127.0.0.1","https://8.8.8.8","https://100.128.0.1"}) {
            try {new Transport(invalid,Transport.randomHex(),"");throw new AssertionError("unsafe origin");}
            catch(IllegalArgumentException expected){}
        }
        require(Transport.privateHost("100.64.0.1") && Transport.privateHost("100.127.255.255"),"tailnet range");
        require(Transport.privateHost("example.tailnet.ts.net"),"tailnet name");
        System.out.println("PASS: packet structure, invalid MACs, origin restrictions, Tailscale addressing");
        if (args.length==0) {videoRanges();return;}
        String base=args[0], pin=Files.readString(Path.of(args[1])).trim(), token=Files.readString(Path.of(args[2])).trim();
        String init="{\"wake_id\":\"\",\"wake_time\":0,\"relay_receipt\":\"\"}";
        Transport transport=new Transport(base,token,pin);
        Transport.Reply r=transport.post("/mobile/session",init);
        require(!r.cookie.isEmpty(),"cookie");
        try {new Transport(base,token,"0".repeat(64)).post("/mobile/session",init);throw new AssertionError("wrong pin accepted");}
        catch(SSLException expected){}
        try {new Transport(base,Transport.randomHex(),pin).post("/mobile/session",init);throw new AssertionError("wrong key accepted");}
        catch(Transport.Rejected expected){require(expected.code==403,"bad token response");}
        try (Loopback b=new Loopback(transport,r.cookie)) {
            require(request(b,"/","wrong",b.origin,null).contains("403 Error"),"unauthenticated local request");
            require(request(b,"/api/state",b.browserCookie,"https://not-a-peer.invalid","{}").contains("403 Error"),"cross-origin request");
            require(request(b,"/mobile/session",b.browserCookie,b.origin,"{}").contains("403 Error"),"forbidden path");
            String page=request(b,"/",b.browserCookie,b.origin,null);
            require(page.contains("200 Response") && !page.contains(r.cookie) && !page.contains(token),"private root document");
            require(request(b,"/api/state",b.browserCookie,b.origin,"{}").contains("200 Response"),"API request");
            require(request(b,"/api/redirect",b.browserCookie,b.origin,"{}").contains("502 Error"),"redirect guard");
            ByteArrayOutputStream data=new ByteArrayOutputStream();
            b.download("/file?id=test",data);
            require(data.toString("UTF-8").equals("Companion download test."),"download");
            b.activity();
        }
        System.out.println("PASS: TLS pinning, authentication, origin and route checks, API, redirects, file and heartbeat");
    }
}
