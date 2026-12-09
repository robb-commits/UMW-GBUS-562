"""Local web page for the school document assistant: the same application as ask.py, in a browser.

All the work is done by rag.answer_question(): retrieval, section references, the prompt, the Claude call,
the citation guardrail and the single run-log record. This file only collects a question and shows the
public result.

Launch it from the top of the repository, bound to this computer only:
    .venv/bin/python -m streamlit run capstone/web.py --server.address 127.0.0.1 --server.headless true \
        --browser.gatherUsageStats false --client.showErrorDetails none --client.toolbarMode minimal
then open http://127.0.0.1:8501
"""

import re
import sys
from pathlib import Path

import anthropic
import streamlit as st

HERE = Path(__file__).resolve().parent
if str(HERE) not in sys.path:
    sys.path.insert(0, str(HERE))
import rag  # noqa: E402

DEMO_COLLECTION = HERE / "demo-documents"  # always the fictional collection, whatever the environment says
MODEL = "claude-sonnet-5"  # the final prototype's model
EXAMPLE = "As a teacher, what documentation should I require when students use AI for editing at Level 3?"
LOCAL_ADDRESSES = {"127.0.0.1", "localhost"}


def md(text: str) -> str:
    """Text for st.markdown: dollar signs would otherwise be read as math. Raw HTML is never enabled."""
    return text.replace("$", "\\$")


SECTION_NUMBER = re.compile(r"^\d+(?:\.\d+)*\.?\s+")


def place(item: dict) -> str:
    """'Section 4: Level 3: AI for Editing', without repeating the section number in the heading."""
    return f"{item['location']}: {SECTION_NUMBER.sub('', item['heading'])}"


def queue_question() -> None:
    """The Ask button's callback: keep the exact submitted text for this run to process once."""
    st.session_state.pending = st.session_state.get("question", "")


def run_question(question: str) -> dict:
    """Ask the application once. Everything kept for display is public: review fields are removed first."""
    outcome = {"question": question, "result": None, "error": None, "recorded": None}
    try:
        rag.use_collection(DEMO_COLLECTION)
        result = rag.public_result(rag.answer_question(question, model=MODEL))
        outcome["result"] = result
        outcome["recorded"] = result.get("run_log")  # set only after the record was written
    except rag.RunLogError as e:
        if e.result is not None:
            outcome["result"] = rag.public_result(e.result)
        outcome["error"] = f"{rag.safe_error(e)['message']}"
    except rag.RagError as e:
        outcome["error"] = rag.safe_error(e)["message"]
    except anthropic.APIError as e:
        error = rag.safe_error(e)
        outcome["error"] = (f"The Claude API returned an error ({error['type']}): {error['message']} "
                            f"This page can't confirm whether the failed request was recorded in the run log.")
    except Exception as e:  # never a traceback on the page
        outcome["error"] = (f"Unexpected error ({type(e).__name__}). No answer was produced, and this page "
                            f"can't confirm whether the request was recorded in the run log.")
    return outcome


def show_outcome(outcome: dict) -> None:
    st.divider()
    st.markdown("**Question**")
    st.text(outcome["question"])
    result = outcome["result"]
    if result is not None:
        if result.get("withheld"):
            st.warning(md(result["answer"]))
            st.caption("Withheld by the citation guardrail: the generated answer cited a source that wasn't "
                       "retrieved. The blocked text is not displayed here or stored in the public run log.")
        else:
            st.markdown("**Answer**")
            st.markdown(md(result["answer"]))
        for warning in result.get("warnings", []):
            if not (result.get("withheld") and "withheld" in warning):
                st.caption(f"Note: {warning}")

        if result.get("citations"):
            st.markdown("**Citations**")
            st.markdown("\n".join(
                f"- **[{c['tag']}]** {md(c['title'])}, {md(place(c))}"
                for c in result["citations"]))

        if result.get("sources"):
            st.markdown("**Supporting source passages**")
            cited = set(result.get("cited_tags", []))
            for s in result["sources"]:
                label = f"[{s['tag']}] {s['title']}, {place(s)}"
                if s["tag"] in cited:
                    label += " (cited)"
                with st.expander(label):
                    if s.get("added_from"):
                        st.caption(f"Added because [{s['added_from']}] references {s['reference']}.")
                    st.markdown(md(s["text"]))
        st.info("Answers are drafts. Check the cited source sections before relying on an answer.")

    if outcome["error"]:
        st.error(md(outcome["error"]))
    if outcome["recorded"]:
        st.caption(f"Recorded in {outcome['recorded']['path']} (run {outcome['recorded']['run_id']}).")
    elif result is not None:
        st.caption("This run was NOT confirmed as recorded in the run log.")


st.set_page_config(page_title="School Document Assistant")
st.title("School Document Assistant")

address = st.get_option("server.address")
if address not in LOCAL_ADDRESSES:
    # A safeguard only: it stops this page, but doesn't change where the server listens.
    st.error("This prototype is for local demonstration only. Restart it with --server.address 127.0.0.1.")
    st.stop()

try:
    collection = rag.use_collection(DEMO_COLLECTION)
except rag.RagError as e:
    st.error(md(rag.safe_error(e)["message"]))
    st.stop()

st.write("A reference assistant for faculty and staff. Ask a question about the school's AI use, AI assignment "
         "level and copyright policies, including what they require of students. Answers come only from the "
         "documents, with a citation for each statement.")
if collection.get("notice"):
    st.info(md(collection["notice"]))
st.caption("Use fictional demonstration questions only. Do not enter student names or other personal "
           "information. There is no login: this page is a local prototype.")

with st.form("ask"):
    st.text_area("Your question", key="question", placeholder=f"Example: {EXAMPLE}", height=100)
    st.form_submit_button("Ask", type="primary", on_click=queue_question,
                          disabled="pending" in st.session_state)

if "pending" in st.session_state:
    question = st.session_state.pending  # taken out once, below: a rerun can't send it again
    if question.strip():
        with st.spinner("Searching the documents and asking Claude…"):
            try:
                st.session_state.outcome = run_question(question)
            finally:
                del st.session_state.pending
    else:
        del st.session_state.pending
        st.session_state.notice = "Please enter a question."
    st.rerun()  # redraw with the button enabled again

if notice := st.session_state.pop("notice", None):
    st.warning(notice)
if outcome := st.session_state.get("outcome"):
    show_outcome(outcome)
