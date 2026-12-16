package org.localai.companion;

import android.content.Context;
import android.content.SharedPreferences;
import android.security.keystore.KeyGenParameterSpec;
import android.security.keystore.KeyProperties;
import android.util.Base64;
import java.nio.charset.StandardCharsets;
import java.security.KeyStore;
import javax.crypto.Cipher;
import javax.crypto.KeyGenerator;
import javax.crypto.SecretKey;
import javax.crypto.spec.GCMParameterSpec;
import org.json.JSONObject;

/** Pairing material is never exported in intents or stored in plaintext preferences. */
final class Pairing {
    private static final String ALIAS="workspace-pairing-v1";
    final Transport pc, relay;
    final String mac, broadcast;
    private final String raw;
    Pairing(String json) throws Exception {
        if (json.length()>16384) throw new IllegalArgumentException("Invalid pairing file.");
        JSONObject data=new JSONObject(json);
        pc=new Transport(data.getString("url"),data.getString("token"),data.optString("cert_sha256",""));
        String relayUrl=data.optString("relay_url","");
        relay=relayUrl.isEmpty()?null:new Transport(relayUrl,data.getString("relay_token"),data.optString("relay_cert_sha256",""));
        mac=data.optString("mac","");
        broadcast=data.optString("broadcast","255.255.255.255");
        if (!mac.isEmpty()) {Transport.packet(mac);Transport.broadcast(broadcast);}
        raw=json;
    }
    private static KeyStore store() throws Exception {
        KeyStore ks=KeyStore.getInstance("AndroidKeyStore");ks.load(null);return ks;
    }
    private static SecretKey secret(boolean create) throws Exception {
        KeyStore ks=store();
        if (ks.containsAlias(ALIAS)) return (SecretKey)ks.getKey(ALIAS,null);
        if (!create) throw new IllegalStateException("Pair the PC again.");
        KeyGenerator g=KeyGenerator.getInstance(KeyProperties.KEY_ALGORITHM_AES,"AndroidKeyStore");
        g.init(new KeyGenParameterSpec.Builder(ALIAS,KeyProperties.PURPOSE_ENCRYPT|KeyProperties.PURPOSE_DECRYPT)
                .setKeySize(256).setBlockModes(KeyProperties.BLOCK_MODE_GCM)
                .setEncryptionPaddings(KeyProperties.ENCRYPTION_PADDING_NONE).build());
        return g.generateKey();
    }
    private static SharedPreferences prefs(Context context) {
        return context.getSharedPreferences("private-link",Context.MODE_PRIVATE);
    }
    void save(Context context) throws Exception {
        Cipher cipher=Cipher.getInstance("AES/GCM/NoPadding");
        cipher.init(Cipher.ENCRYPT_MODE,secret(true));
        byte[] ciphertext=cipher.doFinal(raw.getBytes(StandardCharsets.UTF_8));
        if (!prefs(context).edit().putString("iv",Base64.encodeToString(cipher.getIV(),Base64.NO_WRAP))
                .putString("data",Base64.encodeToString(ciphertext,Base64.NO_WRAP)).commit())
            throw new java.io.IOException("Could not save this pairing.");
    }
    static Pairing load(Context context) throws Exception {
        SharedPreferences p=prefs(context);
        String data=p.getString("data",null);
        if (data==null) return null;
        Cipher cipher=Cipher.getInstance("AES/GCM/NoPadding");
        cipher.init(Cipher.DECRYPT_MODE,secret(false),new GCMParameterSpec(128,
            Base64.decode(p.getString("iv",""),Base64.NO_WRAP)));
        return new Pairing(new String(cipher.doFinal(Base64.decode(data,Base64.NO_WRAP)),StandardCharsets.UTF_8));
    }
    static void forget(Context context) throws Exception {
        prefs(context).edit().clear().commit();
        store().deleteEntry(ALIAS);
    }
}
