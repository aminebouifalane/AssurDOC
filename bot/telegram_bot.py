"""Bot Telegram AssurDoc (python-telegram-bot), relié à l'API FastAPI.

Commandes : /start /ask /analyze /history /tickets /create_ticket /approve /cancel
Une photo envoyée avec une légende = /analyze.
Le bot ne décide de rien : il transmet l'identifiant Telegram, et l'API l'associe (ou non) à une
identité applicative autorisée ; toutes les permissions sont vérifiées côté serveur.

Lancement : TELEGRAM_TOKEN=... ASSURDOC_BOT_TOKEN=... python bot/telegram_bot.py
"""
import os

import httpx
from telegram import Update
from telegram.ext import Application, CommandHandler, ContextTypes, MessageHandler, filters

API = os.environ.get("ASSURDOC_API", "http://localhost:8000")
BOT_TOKEN = os.environ.get("ASSURDOC_BOT_TOKEN", "")
MAX_LEN = 3900  # limite d'un message Telegram (4096)


def hdr(update: Update) -> dict:
    return {"X-Bot-Token": BOT_TOKEN, "X-Telegram-Id": str(update.effective_user.id)}


def fmt(resp: dict) -> str:
    lines = [f"Statut : {resp.get('status')}", resp.get("answer", "")]
    if resp.get("clarification_question"):
        lines.append(f"❓ {resp['clarification_question']}")
    if resp.get("citations"):
        lines.append("Sources :")
        lines += [f"• {c['document_id']} p.{c['page']} ({c['element_id']})" for c in resp["citations"]]
    lines += [f"⚠️ {u}" for u in resp.get("uncertainties", [])]
    d = resp.get("proposed_action")
    if resp.get("status") == "approval_required" and d:
        lines += ["", "📝 BROUILLON DE DOSSIER", f"Titre : {d['title']}", d["description"], "",
                  f"Pour approuver CE contenu exact : /approve {d['content_sha256'][:8]}", "Pour annuler : /cancel"]
    return "\n".join(x for x in lines if x)[:MAX_LEN]


async def call(update: Update, method: str, path: str, **kw) -> dict | None:
    async with httpx.AsyncClient(timeout=180) as c:
        r = await c.request(method, f"{API}{path}", headers=hdr(update), **kw)
    if r.status_code == 401:
        await update.message.reply_text("⛔ Compte Telegram non associé à un utilisateur autorisé.")
        return None
    if r.status_code >= 400:
        await update.message.reply_text(f"⛔ {r.json().get('detail', r.text)}")
        return None
    return r.json()


async def reply(update: Update, ctx: ContextTypes.DEFAULT_TYPE, resp: dict | None):
    if resp is None:
        return
    if resp.get("status") == "approval_required":
        ctx.user_data["pending"] = {"thread_id": resp["thread_id"],
                                    "content_sha256": resp["proposed_action"]["content_sha256"]}
    elif resp.get("status") in ("claim_created", "cancelled"):
        ctx.user_data.pop("pending", None)
    await update.message.reply_text(fmt(resp))


async def start(update: Update, ctx):
    await update.message.reply_text(
        "AssurDoc (démo) — assistant documentaire sinistres auto.\n"
        "/ask <question>\n/analyze : envoyez une photo avec une légende\n/history <C-1001>\n"
        "/tickets <C-1001>\n/create_ticket <C-1001> <description>\n/approve <code>\n/cancel\n"
        f"Votre identifiant Telegram : {update.effective_user.id} (à associer par l'administrateur)")


async def ask(update: Update, ctx):
    q = " ".join(ctx.args)
    if not q:
        return await update.message.reply_text("Usage : /ask <question>")
    await reply(update, ctx, await call(update, "POST", "/ask", data={"question": q}))


async def photo(update: Update, ctx):
    f = await update.message.photo[-1].get_file()
    data = bytes(await f.download_as_bytearray())
    q = update.message.caption or "Quel est le dégât visible et quelles garanties sont concernées ?"
    await reply(update, ctx, await call(update, "POST", "/analyze", data={"question": q},
                                        files={"image": ("photo.jpg", data, "image/jpeg")}))


async def analyze(update: Update, ctx):
    await update.message.reply_text("Envoyez la photo du dégât avec votre question en légende.")


async def history(update: Update, ctx):
    if not ctx.args:
        return await update.message.reply_text("Usage : /history <numéro client>")
    res = await call(update, "GET", f"/history/{ctx.args[0]}")
    if res:
        lines = [f"Client {res['client']['client_id']} — {res['client']['product']}"]
        lines += [f"• {c['claim_id']} {c['created_at'][:10]} [{c['status']}] {c['title']}" for c in res["claims"]]
        await update.message.reply_text("\n".join(lines))


async def tickets(update: Update, ctx):
    if not ctx.args:
        return await update.message.reply_text("Usage : /tickets <numéro client>")
    res = await call(update, "GET", f"/claims/open/{ctx.args[0]}")
    if res:
        items = res["open_claims"] or []
        await update.message.reply_text("\n".join([f"Dossiers ouverts ({len(items)}) :"] +
                                                  [f"• {c['claim_id']} {c['title']}" for c in items]))


async def create_ticket(update: Update, ctx):
    if len(ctx.args) < 2:
        return await update.message.reply_text("Usage : /create_ticket <C-1001> <description du sinistre>")
    cid, desc = ctx.args[0], " ".join(ctx.args[1:])
    q = f"{desc}. Consulte l'historique et prépare un dossier de sinistre."
    await reply(update, ctx, await call(update, "POST", "/ask", data={"question": q, "client_id": cid}))


async def approve(update: Update, ctx):
    p = ctx.user_data.get("pending")
    if not p:
        return await update.message.reply_text("Aucune action en attente.")
    code = ctx.args[0] if ctx.args else ""
    if code != p["content_sha256"][:8]:
        return await update.message.reply_text("Code d'approbation incorrect : recopiez le code affiché sous le brouillon.")
    await reply(update, ctx, await call(update, "POST", f"/claims/{p['thread_id']}/approve",
                                        json={"content_sha256": p["content_sha256"]}))


async def cancel(update: Update, ctx):
    p = ctx.user_data.get("pending")
    if not p:
        return await update.message.reply_text("Aucune action en attente.")
    await reply(update, ctx, await call(update, "POST", f"/claims/{p['thread_id']}/cancel"))


def build_app(token: str) -> Application:
    app = Application.builder().token(token).build()
    for name, fn in [("start", start), ("ask", ask), ("analyze", analyze), ("history", history),
                     ("tickets", tickets), ("create_ticket", create_ticket), ("approve", approve), ("cancel", cancel)]:
        app.add_handler(CommandHandler(name, fn))
    app.add_handler(MessageHandler(filters.PHOTO, photo))
    return app


if __name__ == "__main__":
    build_app(os.environ["TELEGRAM_TOKEN"]).run_polling()
