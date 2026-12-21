/**
 * v2ray-sub-worker - Cloudflare Worker
 * Single permanent-link proxy + /health diagnostic + optional Telegram bot.
 * Zero-dependency ES module.
 *
 * Routes:
 *   GET  /           -> returns the single permanent /sub/all link info
 *   GET  /sub/:name  -> subscription proxy (GitHub Raw with jsDelivr fallback)
 *   GET  /health     -> upstream connectivity diagnostic
 *   POST /webhook    -> Telegram bot webhook
 *
 * Env vars (set via `wrangler var put` / `wrangler secret put`):
 *   GITHUB_RAW_BASE   e.g. https://raw.githubusercontent.com/user/repo/main/subs
 *   BOT_TOKEN         Telegram bot token
 *   REQUIRED_CHANNEL  Optional @channel for force-join
 */

export default {
  async fetch(request, env, ctx) {
    const url = new URL(request.url);
    const path = url.pathname;
    const method = request.method;

    // --- Health check ---
    if (path === "/health" && method === "GET") {
      return handleHealth(env);
    }

    // --- Root info ---
    if (path === "/" || path === "") {
      return new Response(
        `🌍 Global Auto-VPN\nPermanent link: ${env.GITHUB_RAW_BASE || "not set"}/sub/all\n\n` +
        `Endpoints:\n  GET  /sub/all\n  GET  /sub/nl\n  GET  /sub/de\n  GET  /sub/fi\n  GET  /sub/in\n  GET  /sub/us\n  GET  /sub/gb\n  GET  /sub/sg\n  GET  /sub/jp\n  GET  /health\n  POST /webhook`,
        {
          headers: { "Content-Type": "text/plain; charset=utf-8" },
        }
      );
    }

    // --- Subscription proxy ---
    const subMatch = path.match(/^\/sub\/([A-Za-z0-9_-]+)$/);
    if (subMatch && method === "GET") {
      return handleSub(env, subMatch[1]);
    }

    // --- Telegram webhook ---
    if (path === "/webhook" && method === "POST") {
      return handleWebhook(request, env);
    }

    return new Response("Not found", { status: 404 });
  },
};

/* ------------------------------------------------------------------ */
/* Subscription proxy with GitHub Raw + jsDelivr fallback             */
/* ------------------------------------------------------------------ */
async function handleSub(env, name) {
  const validNames = ["all", "nl", "de", "fi", "in", "us", "gb", "sg", "jp"];
  if (!validNames.includes(name)) {
    return new Response("Invalid subscription name", { status: 400 });
  }

  const rawBase = env.GITHUB_RAW_BASE || "";
  const candidates = [];

  if (rawBase) {
    candidates.push(`${rawBase.replace(/\/$/, "")}/${name}.txt`);
  }
  // jsDelivr fallback (works for public GitHub repos)
  const ghMatch = rawBase.match(/github\.com\/([^\/]+)\/([^\/]+)\/main\/subs/);
  if (ghMatch) {
    candidates.push(
      `https://cdn.jsdelivr.net/gh/${ghMatch[1]}/${ghMatch[2]}@main/subs/${name}.txt`
    );
  }

  let lastError = null;
  for (const target of candidates) {
    try {
      const res = await fetch(target, { cf: { cacheTtl: 300 } });
      if (res.ok) {
        const body = await res.text();
        if (body && body.length > 0) {
          return new Response(body, {
            headers: {
              "Content-Type": "text/plain; charset=utf-8",
              "Profile-Update-Interval": "1",
              "Subscription-Userinfo": "upload=0; download=0; total=0; expire=0",
              "Profile-Title": "Global Auto-VPN",
              "Cache-Control": "no-store",
              "Access-Control-Allow-Origin": "*",
            },
          });
        }
      }
      lastError = `HTTP ${res.status} from ${target}`;
    } catch (err) {
      lastError = err.message;
    }
  }

  return new Response(
    `Subscription not available. Last error: ${lastError}\n\n` +
    `Set GITHUB_RAW_BASE via: wrangler var put GITHUB_RAW_BASE "https://raw.githubusercontent.com/YOUR_USER/YOUR_REPO/main/subs"`,
    { status: 502 }
  );
}

/* ------------------------------------------------------------------ */
/* Health diagnostic                                                  */
/* ------------------------------------------------------------------ */
async function handleHealth(env) {
  const rawBase = env.GITHUB_RAW_BASE || "";
  const results = {
    configured: !!rawBase,
    githubRawBase: rawBase || "NOT SET",
    upstreamStatus: null,
    liveServers: 0,
    status: "CHECKING",
  };

  if (!rawBase) {
    results.status = "ERROR: GITHUB_RAW_BASE not configured";
    return new Response(JSON.stringify(results, null, 2), {
      headers: { "Content-Type": "application/json; charset=utf-8" },
      status: 500,
    });
  }

  const target = `${rawBase.replace(/\/$/, "")}/all.txt`;
  try {
    const res = await fetch(target, { cf: { cacheTtl: 0 } });
    results.upstreamStatus = res.status;
    if (res.ok) {
      const body = await res.text();
      // Count links (vless://, trojan://, hy2://, hysteria2://)
      const linkCount = (body.match(/(vless|trojan|hy2|hysteria2):\/\//g) || []).length;
      results.liveServers = linkCount;
      results.status = linkCount >= 5 ? "OK" : "WARNING: FEW NODES";
    } else {
      results.status = `ERROR: GitHub Raw returned ${res.status}`;
    }
  } catch (err) {
    results.status = `ERROR: ${err.message}`;
  }

  return new Response(JSON.stringify(results, null, 2), {
    headers: { "Content-Type": "application/json; charset=utf-8" },
  });
}

/* ------------------------------------------------------------------ */
/* Telegram helpers                                                   */
/* ------------------------------------------------------------------ */
async function tgSend(token, chatId, payload) {
  try {
    await fetch(`https://api.telegram.org/bot${token}/sendMessage`, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ chat_id: chatId, ...payload }),
    });
  } catch (err) {
    // ignore
  }
}

async function tgSendPhoto(token, chatId, photoUrl, caption) {
  try {
    await fetch(`https://api.telegram.org/bot${token}/sendPhoto`, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ chat_id, photo: photoUrl, caption }),
    });
  } catch (err) {
    // ignore
  }
}

async function tgAnswerCallback(token, callbackQueryId, text, showAlert = false) {
  try {
    await fetch(`https://api.telegram.org/bot${token}/answerCallbackQuery`, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ callback_query_id: callbackQueryId, text, show_alert: showAlert }),
    });
  } catch (err) {
    // ignore
  }
}

async function tgEditMessage(token, chatId, messageId, payload) {
  try {
    await fetch(`https://api.telegram.org/bot${token}/editMessageText`, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ chat_id, message_id: messageId, ...payload }),
    });
  } catch (err) {
    // ignore
  }
}

async function checkChannelMember(token, channel, userId) {
  try {
    const res = await fetch(
      `https://api.telegram.org/bot${token}/getChatMember?chat_id=${encodeURIComponent(channel)}&user_id=${userId}`
    );
    if (!res.ok) return null;
    const data = await res.json();
    return data.ok ? data.result.status : null;
  } catch (err) {
    return null;
  }
}

function mainMenuKeyboard() {
  return {
    inline_keyboard: [
      [{ text: "🌍 All Countries (Permanent Link)", callback_data: "sub_all" }],
      [
        { text: "🇳🇱 NL", callback_data: "sub_nl" },
        { text: "🇩🇪 DE", callback_data: "sub_de" },
        { text: "🇮🇳 IN", callback_data: "sub_in" },
      ],
      [
        { text: "🇫🇮 FI", callback_data: "sub_fi" },
        { text: "🇺🇸 US", callback_data: "sub_us" },
        { text: "🇬🇧 GB", callback_data: "sub_gb" },
      ],
      [
        { text: "🇸🇬 SG", callback_data: "sub_sg" },
        { text: "🇯🇵 JP", callback_data: "sub_jp" },
        { text: "📱 How to Connect", callback_data: "howto" },
      ],
    ],
  };
}

async function sendSubLink(token, chatId, rawBase, code) {
  const label = code === "all" ? "🌍 All Countries" : `🏳️ ${code.toUpperCase()}`;
  const subUrl = `${rawBase.replace(/\/$/, "")}/${code}.txt`;

  const text =
    `${label} — Permanent subscription link:\n<code>${subUrl}</code>\n\n` +
    `Paste this URL into your V2Ray app (v2rayN, v2rayNG, Streisand, v2Box, Nekoray).\n` +
    `It auto-updates every hour — never change it again.`;

  const qrUrl = `https://api.qrserver.com/v1/create-qr-code/?size=300x300&data=${encodeURIComponent(subUrl)}`;

  await tgSend(token, chatId, {
    text,
    parse_mode: "HTML",
    reply_markup: {
      inline_keyboard: [[{ text: "⬅️ Back to Menu", callback_data: "menu" }]],
    },
  });

  try {
    await tgSendPhoto(token, chatId, qrUrl, `QR: ${label}`);
  } catch (err) {
    // ignore
  }
}

/* ------------------------------------------------------------------ */
/* Telegram webhook handler                                           */
/* ------------------------------------------------------------------ */
async function handleWebhook(request, env) {
  const token = env.BOT_TOKEN;
  if (!token) {
    return new Response("BOT_TOKEN not configured", { status: 500 });
  }

  let update;
  try {
    update = await request.json();
  } catch (err) {
    return new Response("Invalid JSON", { status: 400 });
  }

  const message = update.message || update.edited_message;
  const callback = update.callback_query;

  if (callback) {
    const data = callback.data;
    const chatId = callback.message.chat.id;
    const messageId = callback.message.message_id;
    const fromId = callback.from.id;
    const requiredChannel = env.REQUIRED_CHANNEL || "";

    if (data === "verify") {
      if (requiredChannel) {
        const status = await checkChannelMember(token, requiredChannel, fromId);
        if (status === "left" || status === "kicked" || status === null) {
          await tgAnswerCallback(token, callback.id, "❌ You haven't joined yet.", true);
          return new Response("ok");
        }
      }
      await tgEditMessage(token, chatId, messageId, {
        text: "✅ Verified! Choose a subscription below:",
        reply_markup: mainMenuKeyboard(),
      });
      await tgAnswerCallback(token, callback.id, "Verified ✅");
      return new Response("ok");
    }

    if (data === "menu") {
      if (requiredChannel) {
        const status = await checkChannelMember(token, requiredChannel, fromId);
        if (status === "left" || status === "kicked" || status === null) {
          await tgAnswerCallback(token, callback.id, "❌ Please join the channel first.", true);
          return new Response("ok");
        }
      }
      await tgEditMessage(token, chatId, messageId, {
        text: "🌍 Choose a country or All Countries:",
        reply_markup: mainMenuKeyboard(),
      });
      await tgAnswerCallback(token, callback.id);
      return new Response("ok");
    }

    const countryMap = {
      sub_all: "all",
      sub_nl: "nl", sub_de: "de", sub_in: "in", sub_fi: "fi",
      sub_us: "us", sub_gb: "gb", sub_sg: "sg", sub_jp: "jp",
    };
    const code = countryMap[data];
    if (code) {
      await tgAnswerCallback(token, callback.id, "Generating link...");
      await sendSubLink(token, chatId, env.GITHUB_RAW_BASE || "", code);
      return new Response("ok");
    }

    if (data === "howto") {
      await tgEditMessage(token, chatId, messageId, {
        text: "📱 How to Connect:\n1. Copy the permanent subscription link above\n2. Open your V2Ray client\n3. Add subscription → paste the URL\n4. Enable any node and connect\n\nThe link updates automatically every hour.",
        reply_markup: {
          inline_keyboard: [[{ text: "⬅️ Back", callback_data: "menu" }]],
        },
      });
      await tgAnswerCallback(token, callback.id);
      return new Response("ok");
    }

    return new Response("ok");
  }

  if (message) {
    const chatId = message.chat.id;
    const userId = message.from.id;
    const requiredChannel = env.REQUIRED_CHANNEL || "";

    if (requiredChannel) {
      const status = await checkChannelMember(token, requiredChannel, userId);
      if (status === "left" || status === "kicked" || status === null) {
        await tgSend(token, chatId, {
          text: "🔒 Please join our channel to access the permanent subscription link:",
          reply_markup: {
            inline_keyboard: [
              [{ text: "📢 Join Channel", url: `https://t.me/${requiredChannel.replace(/^@/, "")}` }],
              [{ text: "✅ I Joined (Verify)", callback_data: "verify" }],
            ],
          },
        });
        return new Response("ok");
      }
    }

    const rawBase = env.GITHUB_RAW_BASE || "";
    if (!rawBase) {
      await tgSend(token, chatId, { text: "❌ GITHUB_RAW_BASE not configured on worker." });
      return new Response("ok");
    }

    await tgSend(token, chatId, {
      text: "🌍 Welcome to Global Auto-VPN. Choose a subscription:",
      reply_markup: mainMenuKeyboard(),
    });
    return new Response("ok");
  }

  return new Response("ok");
}
