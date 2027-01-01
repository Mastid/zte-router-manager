package com.xiaoya.zterouter;

import org.json.JSONObject;

import java.io.ByteArrayOutputStream;
import java.io.InputStream;
import java.io.OutputStream;
import java.net.HttpURLConnection;
import java.net.URL;
import java.util.LinkedHashMap;
import java.util.List;
import java.util.Map;

/**
 * ZTEPlus（http://192.168.5.1:9099）会话客户端。
 * 只负责用面板密码登录 9099、拿到会话 Cookie 注入内嵌 WebView；
 * 不访问路由器原厂后台，原厂加密/令牌逻辑已全部移除。
 */
public class ZtePlusClient {

    private static final String BASE = "http://192.168.5.1:9099";
    private final Object lock = new Object();

    private String password = "";
    private String cookie = "";
    private String csrf = "";

    public ZtePlusClient(String pwd) {
        this.password = pwd == null ? "" : pwd.trim();
    }

    public void setPassword(String pwd) {
        synchronized (lock) {
            this.password = pwd == null ? "" : pwd.trim();
            this.cookie = "";
            this.csrf = "";
        }
    }

    public String getPassword() {
        return password;
    }

    public static String baseUrl() {
        return BASE;
    }

    /** 确保已登录 9099，返回可注入 WebView 的 Cookie；未配密码或无网络时返回空串 */
    public String cookieForWebView() {
        synchronized (lock) {
            try {
                if (cookie.length() == 0 && password.length() > 0) {
                    if (!"ok".equals(login())) return "";
                }
                return cookie;
            } catch (Throwable t) {
                return "";
            }
        }
    }

    /** 登录 9099，成功后填充 cookie 与 csrf；返回 ok / badpwd / error */
    private String login() {
        cookie = "";
        csrf = "";
        try {
            JSONObject body = new JSONObject();
            body.put("password", password);
            body.put("remember", "30d");
            Reply r = request("POST", "/api/v1/auth/login", body.toString(), false);
            if (r.code == 200) {
                JSONObject j = optJson(r.text);
                if (j != null && j.has("csrf_token")) csrf = j.optString("csrf_token");
                Reply sr = request("GET", "/api/v1/auth/state", null, true);
                JSONObject st = sr.code == 200 ? optJson(sr.text) : null;
                if (st != null && st.optBoolean("authenticated")) {
                    if (st.has("csrf_token")) csrf = st.optString("csrf_token");
                    return "ok";
                }
                return cookie.length() > 0 ? "ok" : "error";
            }
            JSONObject j = optJson(r.text);
            String err = j == null ? "" : j.optString("error", "");
            return ("invalid_credentials".equals(err) || "setup_required".equals(err)
                    || r.code == 401) ? "badpwd" : "error";
        } catch (Throwable t) {
            return "error";
        }
    }

    private static class Reply {
        int code;
        String text;
        List<String> setCookies;
    }

    private Reply request(String method, String path, String body, boolean withCookie) throws Exception {
        HttpURLConnection c = (HttpURLConnection) new URL(BASE + path).openConnection();
        c.setRequestMethod(method);
        c.setConnectTimeout(4500);
        c.setReadTimeout(7000);
        c.setInstanceFollowRedirects(false);
        c.setUseCaches(false);
        c.setRequestProperty("Cache-Control", "no-store");
        c.setRequestProperty("Accept", "application/json, text/plain, */*");
        if (body != null) c.setRequestProperty("Content-Type", "application/json");
        if (withCookie && cookie.length() > 0) c.setRequestProperty("Cookie", cookie);
        if (csrf.length() > 0 && !"GET".equals(method)) c.setRequestProperty("X-CSRF-Token", csrf);
        if (body != null) {
            byte[] b = body.getBytes("UTF-8");
            c.setDoOutput(true);
            c.setFixedLengthStreamingMode(b.length);
            OutputStream os = c.getOutputStream();
            os.write(b);
            os.close();
        }
        int code = c.getResponseCode();
        String text = readAll(code >= 400 ? c.getErrorStream() : c.getInputStream());
        List<String> sc = c.getHeaderFields().get("Set-Cookie");
        if (sc == null) sc = c.getHeaderFields().get("set-cookie");
        Reply r = new Reply();
        r.code = code;
        r.text = text;
        r.setCookies = sc;
        c.disconnect();
        mergeCookies(sc);
        return r;
    }

    private void mergeCookies(List<String> sc) {
        if (sc == null || sc.isEmpty()) return;
        Map<String, String> map = new LinkedHashMap<String, String>();
        for (String s : cookie.split(";")) {
            int p = s.indexOf('=');
            if (p > 0) map.put(s.substring(0, p).trim(), s.substring(p + 1).trim());
        }
        for (String line : sc) {
            if (line == null) continue;
            int p = line.indexOf('=');
            if (p <= 0) continue;
            String name = line.substring(0, p).trim();
            String val = line.substring(p + 1).split(";", 2)[0].trim();
            if ("".equals(val)) map.remove(name);
            else map.put(name, val);
        }
        StringBuilder sb = new StringBuilder();
        for (Map.Entry<String, String> e : map.entrySet()) {
            if (sb.length() > 0) sb.append("; ");
            sb.append(e.getKey()).append('=').append(e.getValue());
        }
        cookie = sb.toString();
    }

    private static JSONObject optJson(String s) {
        try {
            return new JSONObject(s);
        } catch (Exception e) {
            return null;
        }
    }

    private static String readAll(InputStream in) throws Exception {
        if (in == null) return "";
        ByteArrayOutputStream bo = new ByteArrayOutputStream();
        byte[] buf = new byte[4096];
        int n;
        try {
            while ((n = in.read(buf)) > 0) bo.write(buf, 0, n);
        } finally {
            try { in.close(); } catch (Exception ignored) {}
        }
        return new String(bo.toByteArray(), "UTF-8");
    }

    public static String jstr(String s) {
        if (s == null) return "null";
        StringBuilder sb = new StringBuilder("\"");
        for (int i = 0; i < s.length(); i++) {
            char c = s.charAt(i);
            if (c == '"') sb.append("\\\"");
            else if (c == '\\') sb.append("\\\\");
            else if (c == '\n') sb.append("\\n");
            else if (c == '\r') sb.append("\\r");
            else if (c == '\t') sb.append("\\t");
            else if (c < 0x20) sb.append(String.format("\\u%04x", (int) c));
            else sb.append(c);
        }
        return sb.append('"').toString();
    }
}
