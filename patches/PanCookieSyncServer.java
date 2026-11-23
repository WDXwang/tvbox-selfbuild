package com.github.tvbox.osc.util;

import java.io.BufferedReader;
import java.io.IOException;
import java.io.InputStreamReader;
import java.io.OutputStream;
import java.net.Inet4Address;
import java.net.InetAddress;
import java.net.NetworkInterface;
import java.net.ServerSocket;
import java.net.Socket;
import java.net.URLDecoder;
import java.util.Collections;
import java.util.HashMap;
import java.util.Map;

/**
 * [TVB-CUSTOM:PAN-SYNC]
 * 局域网扫码录入网盘 Cookie：电视端起一个极简 HTTP 服务，手机扫码后在本机网页里粘贴 Cookie，
 * 提交即回传写进电视。全程只走局域网，不经过任何第三方服务器。
 * 故意不依赖任何库（也不依赖 android.*），只做 HTTP 收发，Cookie 的读写由调用方处理。
 */
public class PanCookieSyncServer {

    public interface Callback {
        void onSave(String quark, String uc, String baidu);
    }

    private final String initQuark;
    private final String initUc;
    private final String initBaidu;
    private final Callback callback;

    private ServerSocket serverSocket;
    private Thread worker;
    private int port = -1;
    private String token = "";
    private volatile boolean running = false;

    public PanCookieSyncServer(String quark, String uc, String baidu, Callback cb) {
        this.initQuark = quark == null ? "" : quark;
        this.initUc = uc == null ? "" : uc;
        this.initBaidu = baidu == null ? "" : baidu;
        this.callback = cb;
    }

    /** 启动服务并返回给手机用的地址；返回 null 表示起不来（端口占用/没有局域网 IP）。 */
    public String start() {
        for (int p = 18086; p <= 18099; p++) {
            try {
                ServerSocket s = new ServerSocket(p);
                s.setReuseAddress(true);
                serverSocket = s;
                port = p;
                break;
            } catch (IOException ignored) {
                // 端口被占，换下一个
            }
        }
        if (serverSocket == null) {
            return null;
        }
        String ip = localIp();
        if (ip == null) {
            stop();
            return null;
        }
        token = Long.toHexString(System.nanoTime() ^ (System.currentTimeMillis() << 8));
        running = true;
        worker = new Thread(new Runnable() {
            @Override
            public void run() {
                loop();
            }
        }, "pan-cookie-sync");
        worker.setDaemon(true);
        worker.start();
        return "http://" + ip + ":" + port + "/?t=" + token;
    }

    public void stop() {
        running = false;
        if (serverSocket != null) {
            try {
                serverSocket.close();
            } catch (IOException ignored) {
            }
            serverSocket = null;
        }
    }

    public boolean isRunning() {
        return running;
    }

    private void loop() {
        while (running) {
            Socket sock = null;
            try {
                sock = serverSocket.accept();
                sock.setSoTimeout(10000);
                handle(sock);
            } catch (Throwable ignored) {
                // accept 被 stop() 关闭时也会走到这里
            } finally {
                if (sock != null) {
                    try {
                        sock.close();
                    } catch (IOException ignored) {
                    }
                }
            }
        }
    }

    private void handle(Socket sock) throws IOException {
        BufferedReader reader = new BufferedReader(new InputStreamReader(sock.getInputStream(), "UTF-8"));
        String requestLine = reader.readLine();
        if (requestLine == null) {
            return;
        }
        String method = "";
        String path = "";
        String[] parts = requestLine.split(" ");
        if (parts.length >= 2) {
            method = parts[0];
            path = parts[1];
        }
        int contentLength = 0;
        String header;
        while ((header = reader.readLine()) != null && header.length() > 0) {
            int idx = header.indexOf(':');
            if (idx > 0 && header.substring(0, idx).trim().equalsIgnoreCase("Content-Length")) {
                try {
                    contentLength = Integer.parseInt(header.substring(idx + 1).trim());
                } catch (NumberFormatException ignored) {
                }
            }
        }
        String body = "";
        if (contentLength > 0 && contentLength < 200000) {
            char[] buf = new char[contentLength];
            int read = 0;
            while (read < contentLength) {
                int r = reader.read(buf, read, contentLength - read);
                if (r < 0) {
                    break;
                }
                read += r;
            }
            body = new String(buf, 0, read);
        }

        if (!tokenOk(path)) {
            respond(sock, "403 Forbidden", pageTip("链接已失效", "这个链接已经过期了，回到电视端重新点\"手机扫码录入\"再扫一次。"));
            return;
        }

        if ("POST".equalsIgnoreCase(method) && path.startsWith("/save")) {
            Map<String, String> params = parseForm(body);
            String quark = params.get("quark");
            String uc = params.get("uc");
            String baidu = params.get("baidu");
            if (callback != null) {
                callback.onSave(quark == null ? "" : quark.trim(),
                        uc == null ? "" : uc.trim(),
                        baidu == null ? "" : baidu.trim());
            }
            respond(sock, "200 OK", pageDone());
            return;
        }
        respond(sock, "200 OK", pageForm());
    }

    private boolean tokenOk(String path) {
        return token.length() > 0 && path.indexOf("t=" + token) >= 0;
    }

    private Map<String, String> parseForm(String body) {
        Map<String, String> map = new HashMap<String, String>();
        if (body == null || body.length() == 0) {
            return map;
        }
        String[] pairs = body.split("&");
        for (int i = 0; i < pairs.length; i++) {
            String pair = pairs[i];
            if (pair.length() == 0) {
                continue;
            }
            int eq = pair.indexOf('=');
            String key;
            String value;
            if (eq < 0) {
                key = pair;
                value = "";
            } else {
                key = pair.substring(0, eq);
                value = pair.substring(eq + 1);
            }
            try {
                key = URLDecoder.decode(key, "UTF-8");
                value = URLDecoder.decode(value, "UTF-8");
            } catch (Throwable ignored) {
            }
            map.put(key, value);
        }
        return map;
    }

    private String localIp() {
        try {
            for (NetworkInterface ni : Collections.list(NetworkInterface.getNetworkInterfaces())) {
                if (ni.isLoopback() || !ni.isUp()) {
                    continue;
                }
                for (InetAddress addr : Collections.list(ni.getInetAddresses())) {
                    if (addr instanceof Inet4Address && addr.isSiteLocalAddress()) {
                        return addr.getHostAddress();
                    }
                }
            }
        } catch (Throwable ignored) {
        }
        return null;
    }

    private void respond(Socket sock, String status, String html) {
        try {
            byte[] bytes = html.getBytes("UTF-8");
            OutputStream out = sock.getOutputStream();
            String head = "HTTP/1.1 " + status + "\r\n"
                    + "Content-Type: text/html; charset=utf-8\r\n"
                    + "Content-Length: " + bytes.length + "\r\n"
                    + "Cache-Control: no-store\r\n"
                    + "Connection: close\r\n"
                    + "\r\n";
            out.write(head.getBytes("UTF-8"));
            out.write(bytes);
            out.flush();
        } catch (IOException ignored) {
        }
    }

    private String head(String title) {
        return "<!DOCTYPE html><html lang='zh-CN'><head><meta charset='utf-8'>"
                + "<meta name='viewport' content='width=device-width,initial-scale=1,maximum-scale=1'>"
                + "<title>" + title + "</title><style>"
                + "body{margin:0;padding:18px;font-family:-apple-system,'PingFang SC',sans-serif;background:#f5f6f8;color:#1a1a1a}"
                + "h2{margin:6px 0 10px;font-size:19px}"
                + ".card{background:#fff;border-radius:12px;padding:14px;margin-bottom:12px;box-shadow:0 1px 3px rgba(0,0,0,.06)}"
                + "label{display:block;font-size:15px;font-weight:600;margin:10px 0 6px}"
                + "textarea{width:100%;box-sizing:border-box;height:86px;font-size:13px;padding:8px;border:1px solid #dcdfe6;border-radius:8px;resize:vertical}"
                + "button{width:100%;padding:14px;font-size:17px;font-weight:600;color:#fff;background:#3478f6;border:0;border-radius:10px;margin-top:6px}"
                + "p{font-size:13px;line-height:1.7;color:#666;margin:8px 0 0}"
                + ".ok{font-size:40px;text-align:center;margin:16px 0 4px}"
                + "</style></head><body>";
    }

    private String pageForm() {
        String t = head("网盘 Cookie 录入") + "<div class='card'>"
                + "<h2>网盘 Cookie 录入</h2>"
                + "<p>粘贴后点保存，会直接写进电视。只走你家局域网，不经过任何服务器。</p>"
                + "<form method='POST' action='/save?t=" + token + "'>"
                + "<label>夸克网盘</label><textarea name='quark' placeholder='整段 Cookie，含 __pus / __puus'>" + esc(initQuark) + "</textarea>"
                + "<label>UC 网盘</label><textarea name='uc' placeholder='整段 Cookie，含 __puus'>" + esc(initUc) + "</textarea>"
                + "<label>百度网盘</label><textarea name='baidu' placeholder='整段 Cookie，含 BDUSS / STOKEN'>" + esc(initBaidu) + "</textarea>"
                + "<button type='submit'>保存到电视</button>"
                + "</form></div>"
                + "<div class='card'><p>夸克：手机浏览器登录 pan.quark.cn，用抓包或扩展导出整段 Cookie<br>"
                + "UC：登录 drive.uc.cn 后导出<br>"
                + "百度：登录 pan.baidu.com 后导出（必须含 BDUSS 与 STOKEN）<br>"
                + "哪一项没有就留空，留空表示清除该项。</p></div>"
                + "</body></html>";
        return t;
    }

    private String pageDone() {
        return head("已保存") + "<div class='card'><div class='ok'>✅</div>"
                + "<h2 style='text-align:center'>已保存到电视</h2>"
                + "<p style='text-align:center'>现在可以关掉这个页面了。<br>回到电视端，重新进一次那条网盘线路即可生效。</p>"
                + "</div></body></html>";
    }

    private String pageTip(String title, String msg) {
        return head(title) + "<div class='card'><h2>" + title + "</h2>"
                + "<p>" + msg + "</p></div></body></html>";
    }

    private String esc(String s) {
        if (s == null) {
            return "";
        }
        StringBuilder sb = new StringBuilder(s.length() + 16);
        for (int i = 0; i < s.length(); i++) {
            char c = s.charAt(i);
            if (c == '&') {
                sb.append("&amp;");
            } else if (c == '<') {
                sb.append("&lt;");
            } else if (c == '>') {
                sb.append("&gt;");
            } else if (c == '"') {
                sb.append("&quot;");
            } else {
                sb.append(c);
            }
        }
        return sb.toString();
    }
}
