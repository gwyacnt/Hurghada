package org.localai.companion;

import java.io.*;
import java.net.*;
import java.nio.charset.StandardCharsets;
import java.security.*;
import java.security.cert.CertificateException;
import java.security.cert.X509Certificate;
import java.util.*;
import javax.net.ssl.*;

/** HTTPS client with no redirects, no ambient proxy credentials and optional exact leaf pinning. */
final class Transport {
    final String origin;
    final String token;
    private final SSLSocketFactory factory;
    static final class Rejected extends IOException {
        final int code;
        Rejected(int code) { super("Request refused (" + code + ")."); this.code = code; }
    }

    Transport(String base, String credential, String fingerprint) throws Exception {
        URI uri = new URI(base.trim());
        String host = uri.getHost();
        if (!"https".equalsIgnoreCase(uri.getScheme()) || host == null || uri.getRawUserInfo() != null
                || uri.getRawQuery() != null || uri.getRawFragment() != null
                || !(uri.getRawPath().isEmpty() || uri.getRawPath().equals("/"))
                || uri.getPort() == 0 || uri.getPort() > 65535 || !privateHost(host))
            throw new IllegalArgumentException("Expected a private HTTPS address or a Tailscale DNS name.");
        if (!credential.matches("[A-Za-z0-9._~+/=-]{20,512}"))
            throw new IllegalArgumentException("Invalid pairing key.");
        origin = "https://" + uri.getRawAuthority();
        token = credential;
        String pin = fingerprint.trim().replace(":", "").toLowerCase(Locale.ROOT);
        if (pin.isEmpty()) { factory = null; return; }
        if (!pin.matches("[a-f0-9]{64}")) throw new IllegalArgumentException("Invalid certificate fingerprint.");
        final byte[] expected = fromHex(pin);
        X509TrustManager trust = new X509TrustManager() {
            public X509Certificate[] getAcceptedIssuers() { return new X509Certificate[0]; }
            public void checkClientTrusted(X509Certificate[] chain, String auth) throws CertificateException {
                throw new CertificateException("Client certificates are not accepted.");
            }
            public void checkServerTrusted(X509Certificate[] chain, String auth) throws CertificateException {
                if (chain == null || chain.length == 0) throw new CertificateException("Missing certificate.");
                chain[0].checkValidity();
                try {
                    byte[] actual = MessageDigest.getInstance("SHA-256").digest(chain[0].getEncoded());
                    if (!MessageDigest.isEqual(actual, expected)) throw new CertificateException("Certificate changed.");
                } catch (GeneralSecurityException ex) { throw new CertificateException("Server identity mismatch.", ex); }
            }
        };
        SSLContext ssl = SSLContext.getInstance("TLS");
        ssl.init(null, new TrustManager[] {trust}, new SecureRandom());
        factory = ssl.getSocketFactory();
        // Keep the platform hostname verifier too. The certificate must identify this host.
    }

    static boolean privateHost(String host) {
        String h = host.toLowerCase(Locale.ROOT);
        if (h.matches("[a-z0-9][a-z0-9.-]*\\.ts\\.net") && !h.contains("..")) return true;
        if (h.matches("\\[fd7a:115c:a1e0:[0-9a-f:]+\\]")) return true;
        try {
            byte[] b = ipv4(h);
            int a=b[0]&255, x=b[1]&255;
            return a == 10 || (a == 172 && x >= 16 && x <= 31) || (a == 192 && x == 168)
                   || (a == 100 && x >= 64 && x <= 127);
        } catch (IllegalArgumentException ex) { return false; }
    }
    static byte[] ipv4(String s) {
        String[] parts = s.split("\\.", -1);
        if (parts.length != 4) throw new IllegalArgumentException("Invalid IPv4 address.");
        byte[] out = new byte[4];
        for (int i=0; i<4; i++) {
            if (!parts[i].matches("0|[1-9][0-9]{0,2}") || Integer.parseInt(parts[i]) > 255)
                throw new IllegalArgumentException("Invalid IPv4 address.");
            out[i] = (byte)Integer.parseInt(parts[i]);
        }
        return out;
    }
    static byte[] fromHex(String value) {
        byte[] result = new byte[value.length()/2];
        for (int i=0; i<result.length; i++) result[i]=(byte)Integer.parseInt(value.substring(i*2, i*2+2),16);
        return result;
    }
    static String randomHex() {
        byte[] bytes = new byte[32];
        new SecureRandom().nextBytes(bytes);
        StringBuilder text = new StringBuilder();
        for (byte x : bytes) text.append(String.format(Locale.ROOT,"%02x",x & 255));
        return text.toString();
    }
    static byte[] packet(String mac) {
        String digits = mac.replace(":", "").replace("-", "");
        if (!digits.matches("[a-fA-F0-9]{12}")) throw new IllegalArgumentException("Invalid Ethernet MAC address.");
        byte[] address = fromHex(digits);
        if ((address[0]&1)!=0 || digits.equals("000000000000")) throw new IllegalArgumentException("Invalid target MAC address.");
        byte[] packet = new byte[102];
        Arrays.fill(packet,0,6,(byte)255);
        for (int i=0; i<16; i++) System.arraycopy(address,0,packet,6+i*6,6);
        return packet;
    }
    static InetAddress broadcast(String input) throws IOException {
        if (!input.equals("255.255.255.255") && !(privateHost(input) && input.matches("[0-9.]+")))
            throw new IllegalArgumentException("Invalid LAN broadcast address.");
        return InetAddress.getByAddress(ipv4(input));
    }
    static void sendWake(DatagramSocket socket, String mac, String broadcast) throws IOException {
        byte[] payload = packet(mac);
        InetAddress dest = broadcast(broadcast);
        socket.setBroadcast(true);
        for (int i=0; i<3; i++)
            socket.send(new DatagramPacket(payload, payload.length, dest,9));
    }
    HttpsURLConnection open(String path, String method, int seconds) throws IOException {
        if (!path.startsWith("/") || path.startsWith("//") || path.contains("\\")
            || path.contains("#") || path.contains("\n") || path.contains("\r")) throw new IOException("Invalid route.");
        HttpsURLConnection c=(HttpsURLConnection)new URL(origin+path).openConnection(Proxy.NO_PROXY);
        if (factory!=null) c.setSSLSocketFactory(factory);
        c.setConnectTimeout(5000);
        c.setReadTimeout(seconds*1000);
        c.setInstanceFollowRedirects(false);
        c.setUseCaches(false);
        c.setRequestMethod(method);
        c.setRequestProperty("Accept-Encoding","identity");
        c.setRequestProperty("Origin",origin);
        c.setRequestProperty("X-Local-AI","desktop");
        return c;
    }
    static class Reply {
        final String body, cookie;
        Reply(String b, String c) {body=b;cookie=c;}
    }
    Reply post(String path, String json) throws IOException {
        HttpsURLConnection c=open(path,"POST",10);
        try {
            c.setRequestProperty("Authorization","Bearer "+token);
            c.setRequestProperty("Content-Type","application/json");
            c.setDoOutput(true);
            byte[] payload=json.getBytes(StandardCharsets.UTF_8);
            c.setFixedLengthStreamingMode(payload.length);
            try (OutputStream out=c.getOutputStream()) {out.write(payload);}
            int status=c.getResponseCode();
            if (status<200 || status>299) throw new Rejected(status);
            String cookie="";
            String value=c.getHeaderField("Set-Cookie");
            if (value!=null) {
                String first=value.split(";",2)[0].trim();
                if (first.matches("localai_mobile=[A-Za-z0-9._~+/=-]{16,512}")) cookie=first;
            }
            try (InputStream in=c.getInputStream()) {
                return new Reply(new String(read(in,65536),StandardCharsets.UTF_8),cookie);
            }
        } finally { c.disconnect(); }
    }
    static byte[] read(InputStream in,int max) throws IOException {
        ByteArrayOutputStream data = new ByteArrayOutputStream();
        byte[] buf=new byte[4096];
        int n;
        while ((n=in.read(buf))!=-1) {
            if (data.size()+n>max) throw new IOException("File is too large.");
            data.write(buf,0,n);
        }
        return data.toByteArray();
    }
    static void copy(InputStream in,OutputStream out,long size) throws IOException {
        byte[] buf=new byte[65536];
        long left=size;
        while (left!=0) {
            int n=in.read(buf,0,left<0 ? buf.length : (int)Math.min(left,buf.length));
            if (n<0) {
                if (left>0) throw new EOFException("Incomplete transfer.");
                break;
            }
            out.write(buf,0,n);
            if (left>0) left-=n;
        }
    }
}
