"""Interface web de démonstration (Streamlit) — consomme l'API FastAPI.

Lancement : streamlit run app/streamlit_app.py   (API attendue sur ASSURDOC_API, défaut http://localhost:8000)
"""
import os

import httpx
import streamlit as st

API = os.environ.get("ASSURDOC_API", "http://localhost:8000")
STATUS = {"answered": "✅ Réponse sourcée", "needs_clarification": "❓ Clarification nécessaire",
          "approval_required": "🖊️ Approbation requise", "claim_created": "📁 Dossier créé",
          "cancelled": "🚫 Annulé", "refused": "⛔ Refusé", "error": "⚠️ Erreur"}

st.set_page_config(page_title="AssurDoc", page_icon="🚗", layout="wide")
st.title("🚗 AssurDoc — assistant sinistres auto")
st.caption("Démonstration pédagogique · assureur fictif « Assurance Atlas (démo) » · "
           "l'assistant cite les documents, il ne décide pas de la prise en charge.")

with st.sidebar:
    key = st.text_input("Clé API", type="password", value=st.session_state.get("key", ""),
                        help="Comptes de démo : demo-gestionnaire, demo-expert, demo-fraude, demo-stagiaire")
    st.session_state["key"] = key
    client_id = st.text_input("Numéro client (optionnel)", placeholder="C-1001")
    if st.button("Historique du client") and client_id:
        r = httpx.get(f"{API}/history/{client_id}", headers={"X-API-Key": key}, timeout=60)
        st.json(r.json())


def headers():
    return {"X-API-Key": st.session_state.get("key", "")}


def show(resp: dict):
    st.subheader(STATUS.get(resp.get("status"), resp.get("status")))
    if resp.get("answer"):
        st.write(resp["answer"])
    if resp.get("clarification_question"):
        st.info(resp["clarification_question"])
    vo = resp.get("visual_observations")
    if vo:
        st.markdown(f"**Observation visuelle** ({vo['source']}) : {vo['description']}")
    if resp.get("citations"):
        st.markdown("**Sources citées**")
        for c in resp["citations"]:
            with st.expander(f"{c['document_id']} · page {c['page']} · {c['element_id']}"):
                st.caption(f"{c['title']} — version {c['version']}")
                if "figure" in c["element_id"]:
                    img = httpx.get(f"{API}/figures/{c['element_id']}", headers=headers(), timeout=60)
                    if img.status_code == 200:
                        st.image(img.content)
                st.write(c["excerpt"])
    for u in resp.get("uncertainties", []):
        st.warning(u)
    if resp.get("history"):
        st.markdown("**Historique du client (MCP)**")
        st.table(resp["history"])
    draft = resp.get("proposed_action")
    if resp.get("status") == "approval_required" and draft:
        st.markdown("### Brouillon de dossier — vérifiez le contenu EXACT avant d'approuver")
        st.text_input("Titre", draft["title"], disabled=True)
        st.text_area("Description", draft["description"], height=160, disabled=True)
        st.caption(f"Empreinte du contenu : {draft['content_sha256'][:16]}…")
        tid = resp["thread_id"]
        c1, c2 = st.columns(2)
        if c1.button("✅ J'approuve ce contenu exact"):
            st.session_state["resp"] = httpx.post(f"{API}/claims/{tid}/approve", headers=headers(),
                                                  json={"content_sha256": draft["content_sha256"]}, timeout=120).json()
            st.rerun()
        if c2.button("🚫 Annuler"):
            st.session_state["resp"] = httpx.post(f"{API}/claims/{tid}/cancel", headers=headers(), timeout=60).json()
            st.rerun()
        with st.expander("Modifier le brouillon (une nouvelle approbation sera exigée)"):
            new_desc = st.text_area("Nouvelle description", draft["description"])
            if st.button("Enregistrer la modification"):
                st.session_state["resp"] = httpx.post(f"{API}/claims/{tid}/edit", headers=headers(),
                                                      json={"description": new_desc}, timeout=60).json()
                st.rerun()
    with st.expander("Détails techniques (versions, budget)"):
        st.json({"versions": resp.get("versions"), "budget": resp.get("budget"), "thread_id": resp.get("thread_id")})


question = st.text_area("Question", placeholder="Voici la photo du pare-brise du client C-1001. Est-ce couvert ? "
                                                "Consulte l'historique et prépare un dossier de sinistre.")
photo = st.file_uploader("Photo (optionnelle)", type=["png", "jpg", "jpeg", "webp"])
if st.button("Envoyer", type="primary"):
    if not st.session_state.get("key"):
        st.error("Saisissez d'abord une clé API dans la barre de gauche (ex. demo-gestionnaire), puis Entrée.")
    elif not question.strip():
        st.error("Écrivez une question.")
    else:
        files = {"image": (photo.name, photo.getvalue(), photo.type)} if photo else None
        data = {"question": question}
        if client_id:
            data["client_id"] = client_id
        with st.spinner("AssurDoc analyse la demande..."):
            try:
                r = httpx.post(f"{API}/ask", headers=headers(), data=data, files=files, timeout=180)
                st.session_state["resp"] = (r.json() if r.status_code == 200 else
                                            {"status": "error", "answer": f"Erreur API {r.status_code} : {r.text[:500]}"})
            except httpx.ConnectError:
                st.session_state["resp"] = {"status": "error", "answer": f"L'API ne répond pas sur {API}. "
                                            "Lancez-la dans un autre terminal : uvicorn assurdoc.api:app --reload"}
            except httpx.TimeoutException:
                st.session_state["resp"] = {"status": "error", "answer": "L'API n'a pas répondu à temps. Regardez son terminal."}

if "resp" in st.session_state:
    show(st.session_state["resp"])