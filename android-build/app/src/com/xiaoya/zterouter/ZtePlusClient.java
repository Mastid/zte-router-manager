package com.xiaoya.zterouter;

import org.json.JSONArray;
import org.json.JSONObject;

import java.io.ByteArrayOutputStream;
import java.io.InputStream;
import java.io.OutputStream;
import java.net.HttpURLConnection;
import java.net.URL;
import java.util.ArrayList;
import java.util.List;

/**
 * 读取 ZTEPlus 面板（http://192.168.5.1:9099）的 CPU / 运行内存 / 可用存储空间。
 *
 * 9099 的 /api/v1/* 需要登录会话：
 *   1) GET  /api/v1/auth/state      -> 已登录时带 csrf_token
 *   2) POST /api/v1/auth/login      -> {"password":"...","remember":"30d"}
 *   3) GET  /api/v1/status          -> storage / uptime_seconds
 *   4) GET  /api/v1/telemetry/live?limit=2 -> samples[].cpu_percent/mem_total_bytes/mem_available_bytes
 * 会话失效（401）自动重登一次。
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

    /** 供内嵌 9099 完整面板的 WebView 使用：确保已登录，返回可注入的会话 Cookie */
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

    public static String baseUrl() {
        return BASE;
    }

    /** 返回给 WebView 的 JSON 字符串，永不抛异常。 */
    public String json() {
        synchronized (lock) {
            try {
                return readJson();
            } catch (Throwable t) {
                return "{\"ok\":false,\"configured\":" + (password.length() > 0)
                        + ",\"error\":" + ZteClient.jstr(String.valueOf(t)) + "}";
            }
        }
    }

    private String readJson() throws Exception {
        JSONObject out = new JSONObject();
        out.put("ok", true);
        out.put("configured", password.length() > 0);
        out.put("source", BASE + "/api/v1/status");

        // 1) 已有会话先探一次；没有密码且没有会话就直接提示配置密码
        if (cookie.length() == 0 && password.length() == 0) {
            out.put("needPwd", true);
            out.put("auth", "needpwd");
            return out.toString();
        }
        if (cookie.length() == 0) {
            String auth = login();
            if (!"ok".equals(auth)) {
                out.put("auth", auth);
                out.put("needPwd", "badpwd".equals(auth));
                return out.toString();
            }
        }

        JSONObject status = get("/api/v1/status");
        if (status == null) {
            // 会话可能过期，重登一次
            String auth = login();
            if (!"ok".equals(auth)) {
                out.put("auth", auth);
                out.put("needPwd", "badpwd".equals(auth));
                return out.toString();
            }
            status = get("/api/v1/status");
        }
        if (status == null) {
            out.put("ok", false);
            out.put("auth", "error");
            out.put("error", "无法读取 9099 状态接口");
            return out.toString();
        }

        JSONObject tele = get("/api/v1/telemetry/live?limit=2");
        JSONObject sample = null;
        if (tele != null) {
            JSONArray arr = tele.optJSONArray("samples");
            if (arr != null && arr.length() > 0) {
                sample = arr.optJSONObject(arr.length() - 1);
            }
            if (sample == null && tele.has("cpu_percent")) sample = tele;
        }
        JSONObject st = status.optJSONObject("storage");
        if (st == null) st = new JSONObject();

        Double cpu = num(status, "cpu_percent", "cpu", "cpuLoad");
        if (cpu == null && sample != null) cpu = num(sample, "cpu_percent", "cpu", "cpuLoad");
        Double memTotal = num(status, "mem_total_bytes", "memTotal", "mem_total");
        Double memFree = num(status, "mem_available_bytes", "memFree", "mem_available");
        if (sample != null) {
            if (memTotal == null) memTotal = num(sample, "mem_total_bytes", "memTotal");
            if (memFree == null) memFree = num(sample, "mem_available_bytes", "memFree");
        }
        Double memUsed = num(status, "mem_used_bytes", "memUsed");
        if (memUsed == null && memTotal != null && memFree != null) memUsed = Math.max(0, memTotal - memFree);

        Double flashFree = num(st, "plugin_free_bytes", "free_bytes", "flash_free_bytes", "flashFree");
        if (flashFree == null) flashFree = num(status, "plugin_free_bytes", "flashFree");
        Double flashTotal = num(st, "plugin_total_bytes", "total_bytes", "flash_total_bytes", "flashTotal");
        if (flashTotal == null) flashTotal = num(status, "plugin_total_bytes", "flashTotal");
        Double flashUsed = num(st, "plugin_installed_bytes", "used_bytes", "flashUsed");
        if (flashUsed == null && flashTotal != null && flashFree != null) {
            flashUsed = Math.max(0, flashTotal - flashFree);
        }
        Double runtimeFree = num(st, "runtime_free_bytes", "runtimeFree");
        Double uptime = num(status, "uptime_seconds", "uptime");

        putNum(out, "cpu", cpu);
        putNum(out, "memTotal", memTotal);
        putNum(out, "memUsed", memUsed);
        putNum(out, "memFree", memFree);
        putNum(out, "flashFree", flashFree);
        putNum(out, "flashTotal", flashTotal);
        putNum(out, "flashUsed", flashUsed);
        putNum(out, "runtimeFree", runtimeFree);
        putNum(out, "uptime", uptime);
        out.put("auth", "ok");
        out.put("needPwd", false);
        out.put("at", System.currentTimeMillis() / 1000);
        return out.toString();
    }

    private static Double num(JSONObject o, String... keys) {
        if (o == null) return null;
        for (String k : keys) {
            if (!o.has(k) || o.isNull(k)) continue;
            try {
                return Double.valueOf(o.getString(k));
            } catch (Exception e) {
                try {
                    return o.getDouble(k);
                } catch (Exception ignored) {
                }
            }
        }
        return null;
    }

    private static void putNum(JSONObject o, String k, Double v) throws Exception {
        if (v == null) return;
        if (Math.abs(v - Math.rint(v)) < 0.0001) o.put(k, (long) Math.rint(v));
        else o.put(k, v);
    }

    /** 登录 9099，成功后填充 cookie 与 csrf；返回 ok / badpwd / error */
    private String login() {
        cookie = "";
        csrf = "";
        try {
            JSONObject body = new JSONObject();
            body.put("password", password);
            body.put("remember", "30d");
            Reply r = request("POST", "/api/v1/auth/login", body.toString(), false, false);
            if (r.code == 200) {
                JSONObject j = optJson(r.text);
                if (j != null && j.has("csrf_token")) csrf = j.optString("csrf_token");
                // 这里不能再走带 401 重登的 get()，否则 state 返回 401 时 login/get 互相递归
                Reply sr = request("GET", "/api/v1/auth/state", null, true, false);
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

    private JSONObject get(String path) {
        try {
            Reply r = request("GET", path, null, true, true);
            return r.code == 200 ? optJson(r.text) : null;
        } catch (Throwable t) {
            return null;
        }
    }

    private static JSONObject optJson(String s) {
        try {
            return new JSONObject(s);
        } catch (Exception e) {
            return null;
        }
    }

    private static class Reply {
        int code;
        String text;
        List<String> setCookies;
    }

    private Reply request(String method, String path, String body, boolean withCookie,
                          boolean retryOn401) throws Exception {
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
        if (code == 401 && retryOn401) {
            String auth = login();
            if ("ok".equals(auth)) {
                return request(method, path, body, true, false);
            }
        }
        return r;
    }

    private void mergeCookies(List<String> sc) {
        if (sc == null || sc.isEmpty()) return;
        java.util.LinkedHashMap<String, String> map = new java.util.LinkedHashMap<String, String>();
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
        for (java.util.Map.Entry<String, String> e : map.entrySet()) {
            if (sb.length() > 0) sb.append("; ");
            sb.append(e.getKey()).append('=').append(e.getValue());
        }
        cookie = sb.toString();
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
}
