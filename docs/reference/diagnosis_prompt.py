# ===== Extracted unchanged from runtime/services/reasoner.py =====
from __future__ import annotations

import json
import re
from typing import Any

# Defined in services/variable_registry.py (file not shared):
from services.variable_registry import registry_excerpt_block, sanitize_present_variables_for_llm

DERIVED_VARIABLE_NAMES = frozenset(
    {
        "mean_annual_precipitation_mm",
        "trend_annual_precipitation_mm",
        "mean_kharif_precipitation",
        "mean_rabi_precipitation",
        "mean_zaid_precipitation",
        "mean_annual_et_mm",
        "trend_annual_et_mm",
        "mean_annual_runoff_mm",
        "trend_annual_runoff_mm",
        "mean_annual_delta_g_mm",
        "trend_annual_delta_g_mm",
        "mean_cropping_intensity",
        "trend_cropping_intensity",
        "mean_kharif_cropped_area_ha",
        "trend_kharif_cropped_area_ha",
        "mean_double_crop_area_ha",
        "trend_double_crop_area_ha",
        "drought_moderate_return_period",
        "drought_severe_return_period",
        "mean_swb_total_area_ha",
        "trend_swb_total_area_ha",
        "mean_swb_rabi_kharif_ratio",
        "trend_swb_rabi_kharif_ratio",
        "drought_mild_spi_score_latest",
        "drought_mild_mai_score_latest",
        "drought_mild_vci_score_latest",
        "drought_severe_moderate_spi_score_latest",
        "drought_severe_moderate_mai_score_latest",
        "drought_severe_moderate_vci_score_latest",
        "drought_severe_moderate_path_score_latest",
        "monsoon_onset_delay_first_year_days",
        "monsoon_onset_delay_lag3_days",
        "monsoon_onset_latest_doy",
        "lulc_cropland_latest_ha",
    }
)

DERIVED_VARIABLE_HINTS: dict[str, str] = {
    "trend_annual_precipitation_mm": "linear slope of annual precipitation (mm/year)",
    "trend_annual_et_mm": "linear slope of annual ET (mm/year)",
    "trend_annual_runoff_mm": "linear slope of annual runoff (mm/year)",
    "trend_annual_delta_g_mm": "linear slope of annual_delta_g_mm (mm/year)",
    "trend_cropping_intensity": "linear slope of cropping_intensity (ratio/year)",
    "trend_kharif_cropped_area_ha": "linear slope of kharif cropped area (ha/year)",
    "trend_double_crop_area_ha": "linear slope of double-crop area (ha/year)",
    "trend_swb_total_area_ha": "linear slope of SWB total area (ha/year)",
    "trend_swb_rabi_kharif_ratio": "linear slope of SWB rabi/kharif ratio",
    "mean_annual_delta_g_mm": "mean of annual groundwater recharge balance P−ET−Runoff",
    "mean_kharif_precipitation": "mean kharif-season precipitation (mm/agricultural year)",
    "mean_rabi_precipitation": "mean rabi-season precipitation (mm/agricultural year)",
    "mean_zaid_precipitation": "mean zaid-season precipitation (mm/agricultural year)",
    "drought_moderate_return_period": "average years between moderate drought kharif seasons",
    "drought_severe_return_period": "average years between severe drought kharif seasons",
    "monsoon_onset_delay_first_year_days": "within-season day-of-year delay of latest vs earliest monsoon onset date",
    "monsoon_onset_delay_lag3_days": "within-season day-of-year delay of latest vs third-from-latest monsoon onset",
    "monsoon_onset_latest_doy": "day-of-year (1–366) of the latest monsoon onset date",
    "lulc_cropland_latest_ha": "latest positive LULC cropland area (ha), skipping trailing zero/missing years",
    "drought_mild_spi_score_latest": "latest-year mild drought SPI trigger score (India Drought Manual)",
    "drought_mild_mai_score_latest": "latest-year mild drought MAI trigger score",
    "drought_mild_vci_score_latest": "latest-year mild drought VCI trigger score",
    "drought_severe_moderate_path_score_latest": "sum of latest-year severe/moderate drought path scores",
}


def _collect_prior_follow_up(session: dict | None) -> tuple[dict[str, Any], list[str]]:
    """Variables already supplied by the user and follow-up question texts already asked."""
    if not session:
        return {}, []
    injected = dict(session.get("injected_variables") or {})
    asked_questions: list[str] = []
    for turn in session.get("turns") or []:
        if not isinstance(turn, dict):
            continue
        response = turn.get("llm_response_json") or {}
        fq = response.get("follow_up_question")
        if fq and str(fq).strip():
            asked_questions.append(str(fq).strip())
        for var in turn.get("missing_vars_asked") or []:
            if var:
                injected.setdefault(str(var), turn.get("user_input", ""))
    return injected, asked_questions


def _split_present_variables(present: dict[str, Any]) -> tuple[dict[str, Any], dict[str, Any]]:
    raw: dict[str, Any] = {}
    derived: dict[str, Any] = {}
    for name, value in (present or {}).items():
        if name in DERIVED_VARIABLE_NAMES:
            derived[name] = value
        else:
            raw[name] = value
    return raw, derived


def _format_present_variables_block(present: dict[str, Any]) -> list[str]:
    present = sanitize_present_variables_for_llm(present)
    raw, derived = _split_present_variables(present)
    lines: list[str] = []
    if raw:
        lines.append(f"Present variables (raw): {json.dumps(raw, default=str)}")
    if derived:
        annotated = {
            name: {
                "value": value,
                "note": DERIVED_VARIABLE_HINTS.get(name, "system-computed derived statistic"),
            }
            for name, value in derived.items()
        }
        lines.append(f"Derived/computed: {json.dumps(annotated, default=str)}")
    if not lines:
        lines.append("Present variables (raw): {}")
    return lines


def _signal_expression(signal: dict[str, Any]) -> str:
    condition = signal.get("condition") or {}
    return str(condition.get("expression") or condition.get("qualitative_description") or "").strip()


def _signal_explanation_one_line(signal: dict[str, Any], *, max_len: int = 160) -> str:
    text = str(signal.get("explanation") or "").strip()
    text = re.sub(r"\s+", " ", text)
    if len(text) > max_len:
        return text[: max_len - 1] + "…"
    return text


def _format_signal_line(signal: dict[str, Any]) -> str:
    sig_id = signal.get("signal_id", "?")
    direction = signal.get("direction", "?")
    expression = _signal_expression(signal)
    return f"  {sig_id} | {direction} | {expression}"


def _format_signals_compact(signals: list[dict[str, Any]]) -> list[str]:
    lines = ["Signals:"]
    for signal in signals:
        if isinstance(signal, dict):
            lines.append(_format_signal_line(signal))
    return lines


def _format_signals_ollama(signals: list[dict[str, Any]]) -> list[str]:
    lines = ["Diagnostic signals:"]
    for signal in signals:
        if not isinstance(signal, dict):
            continue
        sig_id = signal.get("signal_id", "?")
        direction = signal.get("direction", "?")
        expression = _signal_expression(signal)
        explanation = _signal_explanation_one_line(signal)
        lines.append(f"  {sig_id} | {direction} | {expression} | {explanation}")
    return lines


def _format_confounders_ollama(confounders: list[dict[str, Any]]) -> str:
    return f"Confounders: {json.dumps(confounders, default=str)[:1500]}"


def _format_confounders_claude(confounders: list[dict[str, Any]]) -> list[str]:
    lines = ["Confounders:"]
    for item in confounders:
        if not isinstance(item, dict):
            continue
        label = str(item.get("confounder") or "").strip()
        distinguish = str(item.get("how_to_distinguish") or "").strip()
        distinguish = re.sub(r"\s+", " ", distinguish)
        if len(distinguish) > 140:
            distinguish = distinguish[:139] + "…"
        lines.append(f"  - {label} | {distinguish}")
    return lines


def _format_solutions_available(bundle: dict[str, dict]) -> str:
    lines = ["[SOLUTIONS AVAILABLE]"]
    for pathway_id, data in bundle.items():
        solutions = data.get("solutions") or []
        if solutions:
            lines.append(f"{pathway_id}: {json.dumps(solutions, ensure_ascii=False)}")
    if len(lines) == 1:
        lines.append("(none)")
    return "\n".join(lines)


def _format_prior_user_blocks(
    injected_variables: dict[str, Any] | None,
    prior_asked_questions: list[str] | None,
) -> str:
    question_lines = ["[QUESTIONS ALREADY ASKED — do not repeat the same or equivalent question]"]
    if prior_asked_questions:
        question_lines.extend(f"- {q}" for q in prior_asked_questions)
    else:
        question_lines.append("(none)")

    data_lines = ["[DATA ALREADY PROVIDED BY USER — do not ask again]"]
    if injected_variables:
        data_lines.append(json.dumps(injected_variables, default=str))
    else:
        data_lines.append("(none)")

    return "\n".join(question_lines) + "\n\n" + "\n".join(data_lines) + "\n"


def _format_bundle(bundle: dict[str, dict], profile: str) -> str:
    parts: list[str] = []
    for pathway_id, data in bundle.items():
        parts.append(f"Pathway: {pathway_id}")
        parts.append(f"Description: {data.get('description', '')}")
        parts.extend(_format_present_variables_block(data.get("present_variables") or {}))
        missing = data.get("missing_variables") or []
        if missing:
            parts.append(f"Missing variables: {', '.join(missing)}")
        parts.extend(_format_follow_up_policy_block(data))
        card = data.get("evidence_card") or {}
        card_aer = (card.get("aer_tags") if isinstance(card, dict) else None) or data.get("aer_tags") or []
        if card_aer:
            parts.append(f"Card AER context: {', '.join(card_aer)}")
        parts.append(f"Evidence note: {card.get('overall_reasoning_note', '')}")
        signals = card.get("diagnostic_signals") or []
        confounders = card.get("confounders") or []
        if profile == "claude":
            parts.extend(_format_signals_compact(signals))
            parts.extend(_format_confounders_claude(confounders))
        else:
            parts.extend(_format_signals_ollama(signals))
            parts.append(_format_confounders_ollama(confounders))
        parts.append("")
    return "\n".join(parts)


def _format_follow_up_policy_block(data: dict[str, Any]) -> list[str]:
    """Show card-authorized follow-up questions vs signal-only missing vars."""
    lines: list[str] = []
    missing = set(data.get("missing_variables") or [])
    authorized: list[str] = []
    for q in data.get("missing_variable_questions") or []:
        if not isinstance(q, dict):
            continue
        var = str(q.get("missing_variable") or q.get("variable") or "").strip()
        question = str(q.get("question_to_user") or q.get("question") or "").strip()
        if var and question and var in missing:
            authorized.append(f"  - {var}: {question}")
    if authorized:
        lines.append(
            "Authorized follow-up questions (ONLY these may be used for follow_up_question; copy question text exactly):"
        )
        lines.extend(authorized)
    signal_only = data.get("missing_signal_only_variables") or []
    if signal_only:
        lines.append(
            "Missing signal/derived variables (do NOT ask the user; use landscape data and signal evaluation): "
            + ", ".join(signal_only)
        )
    return lines


def _format_location(location: dict[str, Any]) -> str:
    village_line = ", ".join(location.get("village_names") or []) or "none listed"
    aer_code = location.get("nbss_lup_aer_code")
    aer_name = location.get("nbss_lup_aer_name")
    aer_line = ""
    if aer_code:
        aer_line = f"NBSS-LUP AER: {aer_code}"
        if aer_name:
            aer_line += f" ({aer_name})"
        aer_line += "\n"
    return f"""MWS UID: {location.get('uid')} | Location: {location.get('tehsil_label') or location.get('tehsil')} | District: {location.get('district')} | State: {location.get('state')}
{aer_line}Intersecting villages: {village_line}
Aquifer: {location.get('aquifer_class')} ({location.get('aquifer_raw')}) | Terrain cluster: {location.get('terrain_cluster')} ({location.get('terrain_description')})
Area: {location.get('area_ha')} ha"""


def _format_signal_result_line(signal: dict[str, Any]) -> str:
    sig_id = signal.get("signal_id", "?")
    direction = signal.get("direction", "?")
    status = signal.get("status", "?")
    if status == "user_provided_unresolved":
        answer = str(signal.get("user_answer") or "").strip()
        if answer:
            answer = re.sub(r"\s+", " ", answer)
        rule = str(signal.get("update_rule") or signal.get("qualitative_hint") or "").strip()
        rule = re.sub(r"\s+", " ", rule)
        if len(rule) > 200:
            rule = rule[:199] + "…"
        line = f"  {sig_id} | {direction} | UNRESOLVED | user_provided_unresolved"
        if answer:
            line += f' | answer="{answer}"'
        note = str(signal.get("inference_note") or "").strip()
        if note:
            line += f" | {note}"
        if rule:
            line += f" | update_rule: {rule}"
        return line
    if status in {"ok", "user_provided"}:
        result = signal.get("result")
        if result is True:
            label = "TRUE"
        elif result is False:
            label = "FALSE"
        else:
            label = "INTERPRET"
        source = "user_provided" if status == "user_provided" else "ok"
        line = f"  {sig_id} | {direction} | {label} | {source}"
        if status == "user_provided":
            answer = str(signal.get("user_answer") or "").strip()
            if answer:
                answer = re.sub(r"\s+", " ", answer)
                if len(answer) > 80:
                    answer = answer[:79] + "…"
                line += f' | answer="{answer}"'
            excerpt = str(signal.get("update_interpretation") or "").strip()
            if excerpt:
                excerpt = re.sub(r"\s+", " ", excerpt)
                if len(excerpt) > 160:
                    excerpt = excerpt[:159] + "…"
                line += f" | card: {excerpt}"
        return line
    hint = signal.get("qualitative_hint") or ""
    if hint:
        hint = re.sub(r"\s+", " ", hint)
        if len(hint) > 120:
            hint = hint[:119] + "…"
        return f"  {sig_id} | {direction} | NEEDS_LLM ({status}) — {hint}"
    return f"  {sig_id} | {direction} | NEEDS_LLM ({status})"


def _format_signal_evaluation_results(eval_results: dict[str, dict[str, Any]]) -> str:
    if not eval_results:
        return "[SIGNAL EVALUATION RESULTS — server-computed; none]\n"

    lines = [
        "[SIGNAL EVALUATION RESULTS — server-computed; authoritative for status=ok and evaluated user_provided]",
        "Use TRUE/FALSE as given for ok and user_provided rows.",
        "For user_provided_unresolved rows: server could not map the answer automatically — infer TRUE/FALSE using the raw answer and update_rule text; do not ignore the user response.",
        "For remaining NEEDS_LLM signals only, use qualitative_hint / signal explanation.",
        "NEEDS_LLM means the variable is missing from landscape data — treat as unknown, not as a user or farmer report.",
        "Map direction: confirms+TRUE supports pathway; rules_out+TRUE rules out; amplifies+TRUE strengthens co-occurring signals.",
    ]
    for pathway_id, data in eval_results.items():
        summary = data.get("summary") or {}
        lines.append(f"Pathway: {pathway_id}")
        for signal in data.get("signals") or []:
            if isinstance(signal, dict):
                lines.append(_format_signal_result_line(signal))
        lines.append(
            "Summary: "
            f"confirms_true={summary.get('confirms_true', 0)}, "
            f"rules_out_true={summary.get('rules_out_true', 0)}, "
            f"amplifies_true={summary.get('amplifies_true', 0)}, "
            f"needs_llm={summary.get('needs_llm', 0)}"
        )
        note = data.get("evidence_note")
        if note:
            lines.append(f"Evidence note: {note}")
        lines.append("")
    return "\n".join(lines).rstrip() + "\n"


def _registry_excerpt_if_needed(eval_results: dict[str, dict[str, Any]]) -> str:
    needs = any((data.get("summary") or {}).get("needs_llm", 0) > 0 for data in eval_results.values())
    if not needs:
        return ""
    return f"\n[VARIABLE REGISTRY — for NEEDS_LLM signals only]\n{registry_excerpt_block(for_diagnosis=True)}\n"


def _independent_pathway_assessment_rules() -> str:
    return """
[INDEPENDENT PATHWAY ASSESSMENT — expression-blind]
In addition to server_review, assess each candidate pathway independently of signal expressions:
- Use ONLY [LOCATION CONTEXT], present/derived variable values in the bundle, evidence card overall_reasoning_note prose, confounders, and your domain knowledge of Indian watershed hydrology, aquifers, cropping systems, and rural livelihoods.
- Do NOT use diagnostic signal expressions, per-signal qualitative descriptions, or [SIGNAL EVALUATION RESULTS] for this section.
- For every pathway_id in the bundle, judge whether that causal pathway plausibly exists in this micro-watershed (yes | no | uncertain), with confidence high|medium|low.
- Reasoning must cite specific datapoints (variable names and values), not signal IDs or expression outcomes.
- This assessment may disagree with the server; explain when landscape datapoints support a different conclusion than server_review.
"""


def _reviewer_user_query_directive() -> str:
    return """
[ANSWER THE USER'S QUESTION — REVIEWER]
Treat [USER PROBLEM] as the primary deliverable. You are reviewing server-computed pathways, not re-classifying them.
- Read [USER PROBLEM] first: what is the user trying to decide, compare, explain, or prioritise?
- panel_update_explanation MUST open with a direct, practical answer to [USER PROBLEM] in plain language.
  Then explain how the server-confirmed pathways (from [SERVER DIAGNOSIS].confirmed_pathways) jointly support that answer.
  Name each confirmed pathway_id and cite key server TRUE/FALSE signals. Do not give a generic landscape summary that ignores the user's question.
- Reference [SERVER DIAGNOSIS].panel_updates — briefly say why those highlighted charts help verify the answer (the server chose them; explain their relevance to [USER PROBLEM]).
- For each server_review entry with a pathway_comment, include an explicit "For this question:" clause linking that pathway to [USER PROBLEM].
- If evidence is insufficient to fully answer [USER PROBLEM], say so in panel_update_explanation and note which uncertain pathways or follow-up gaps block a complete answer.
- Do not contradict server TRUE/FALSE for status=ok signals. Use partial/disagree only for interpretation or emphasis, not to invent new pathway lists.
"""


def _reviewer_intro_line() -> str:
    return (
        "You are reviewing a server-computed watershed diagnosis for Indian micro-watersheds. "
        "The server owns confirmed_pathways, uncertain_pathways, follow-up selection, and the base "
        "solutions list. Your job is to comment on the server evaluation, answer [USER PROBLEM], "
        "and optionally suggest solution prioritisation — not to re-classify pathways."
    )


def _format_server_diagnosis_for_reviewer(server_response: dict[str, Any]) -> str:
    payload = {
        "confirmed_pathways": server_response.get("confirmed_pathways") or [],
        "uncertain_pathways": server_response.get("uncertain_pathways") or [],
        "solutions": server_response.get("solutions") or [],
        "panel_updates": server_response.get("panel_updates") or [],
        "panel_update_explanation": server_response.get("panel_update_explanation"),
        "follow_up_question": server_response.get("follow_up_question"),
        "follow_up_variable": server_response.get("follow_up_variable"),
        "diagnosis_revision": server_response.get("diagnosis_revision"),
    }
    return json.dumps(payload, default=str, indent=2)


def _reviewer_task_section(*, is_revision: bool = False) -> str:
    change_task = ""
    if is_revision:
        change_task = """
6. Set change_review to a short object summarising whether you agree with the server diagnosis_revision
   (pathway moves and MCQ implication). Example:
   {"summary": "...", "agrees_with_revision": true}
"""
    else:
        change_task = """
6. Set change_review to null on the initial turn.
"""
    return f"""[REVIEWER TASK]
1. Read [SERVER DIAGNOSIS] and [SIGNAL EVALUATION RESULTS]. Do NOT output confirmed_pathways or uncertain_pathways.
2. For each pathway in confirmed_pathways or uncertain_pathways, add a server_review entry with:
   pathway_id, agreement (agree|partial|disagree), optional signal_notes (signal_id, server_result, comment),
   and pathway_comment linking the pathway to [USER PROBLEM] when relevant. This is your opinion of the server's pathway evaluation.
3. Separately complete independent_pathway_review for every pathway in the bundle — expression-blind assessment per rules below.
4. Set panel_update_explanation to 2–4 sentences: (a) direct answer to [USER PROBLEM] first,
   (b) how server-confirmed pathways address it with pathway_id names and key signals,
   (c) why [SERVER DIAGNOSIS].panel_updates charts help verify that answer,
   (d) note any partial disagreement in server_review without contradicting server TRUE/FALSE for status=ok signals.
5. Optionally set solutions_review with notes and priority_order — priority_order must be a reordering
   of items from [SERVER DIAGNOSIS].solutions only (subset allowed).
6. Set follow_up_question to null — the server selects follow-up questions.
{change_task}
{_independent_pathway_assessment_rules()}
{_reviewer_user_query_directive()}
Return JSON with exactly these keys:
{{
  "server_review": [
    {{
      "pathway_id": "...",
      "agreement": "agree|partial|disagree",
      "signal_notes": [{{"signal_id": "...", "server_result": true, "comment": "..."}}],
      "pathway_comment": "..."
    }}
  ],
  "independent_pathway_review": [
    {{
      "pathway_id": "...",
      "pathway_present": "yes|no|uncertain",
      "confidence": "high|medium|low",
      "reasoning": "...",
      "key_datapoints": ["variable_or_fact", "..."]
    }}
  ],
  "change_review": null,
  "panel_update_explanation": "...",
  "solutions_review": {{"notes": "...", "priority_order": ["..."]}},
  "follow_up_question": null
}}
Output valid JSON only. No prose outside JSON.
IMPORTANT: Output ONLY the JSON object. No markdown fences."""


def _build_reviewer_prompt(
    *,
    location: dict,
    problem_description: str,
    bundle: dict[str, dict],
    server_response: dict[str, Any],
    signal_eval: dict[str, dict[str, Any]],
    follow_up_context: str | None = None,
    injected_variables: dict[str, Any] | None = None,
    prior_asked_questions: list[str] | None = None,
    is_revision: bool = False,
) -> str:
    follow_block = ""
    if follow_up_context:
        follow_block = f"\n[USER FOLLOW-UP ANSWER]\n{follow_up_context}\n"

    revision_block = ""
    if is_revision and server_response.get("diagnosis_revision"):
        revision_block = (
            "\n[SERVER REVISION — after follow-up answer]\n"
            f"{json.dumps(server_response.get('diagnosis_revision'), default=str, indent=2)}\n"
        )

    signal_results_block = _format_signal_evaluation_results(signal_eval)
    registry_block = _registry_excerpt_if_needed(signal_eval)

    return f"""{_reviewer_intro_line()}

[LOCATION CONTEXT]
{_format_location(location)}

[USER PROBLEM]
{problem_description}
{follow_block}{revision_block}
[SERVER DIAGNOSIS — canonical; do not replace pathway lists]
{_format_server_diagnosis_for_reviewer(server_response)}

[MWS VARIABLE VALUES AND CANDIDATE PATHWAYS]
{_format_bundle(bundle, "ollama")}

{signal_results_block}{registry_block}
{_format_solutions_available(bundle)}

{_format_prior_user_blocks(injected_variables, prior_asked_questions)}
{_reviewer_task_section(is_revision=is_revision)}
"""