"""Strict option-chain open-interest context for JARVIS paper signals."""
from __future__ import annotations
import math
from collections.abc import Mapping, Sequence
from typing import Any

def _finite(value: Any) -> float | None:
    if isinstance(value, bool) or value is None:
        return None
    try:
        number = float(value)
    except (TypeError, ValueError, OverflowError):
        return None
    return number if math.isfinite(number) else None

def _number(row: Mapping[str, Any], names: tuple[str, ...]) -> float | None:
    for name in names:
        if name in row:
            return _finite(row.get(name))
    return None

def _no_trade(reason: str, details: list[str] | None = None) -> dict:
    return {"status":"unverified","decision":"NO_TRADE","oi_bias":"UNKNOWN",
        "direction_aligned":False,"pcr":None,"call_open_interest":None,
        "put_open_interest":None,"call_oi_change":None,"put_oi_change":None,
        "blockers":[reason, *(details or [])],"mode":"READ_ONLY"}

def evaluate_option_chain_oi(contracts: Sequence[Mapping[str, Any]] | None, *,
    intended_direction: str, minimum_pcr: float = 1.20, maximum_pcr: float = 0.80) -> dict:
    """Strictly aggregate CE/PE OI; incomplete or non-aligning data cannot confirm."""
    direction = str(intended_direction or "").strip().upper()
    if direction not in {"LONG_CALL","LONG_PUT"}:
        raise ValueError("intended_direction must be LONG_CALL or LONG_PUT.")
    minimum, maximum = _finite(minimum_pcr), _finite(maximum_pcr)
    if minimum is None or maximum is None or not 0 < maximum < minimum:
        raise ValueError("PCR thresholds must be finite, positive, and ordered.")
    if not isinstance(contracts, Sequence) or isinstance(contracts, (str,bytes)) or not contracts:
        return _no_trade("OPTION_CHAIN_MISSING")
    totals = {"CE":{"oi":0.0,"change":0.0,"count":0},"PE":{"oi":0.0,"change":0.0,"count":0}}
    missing=[]
    for index, contract in enumerate(contracts):
        if not isinstance(contract, Mapping):
            missing.append(f"CONTRACT_{index}_INVALID"); continue
        side=str(contract.get("option_type") or "").strip().upper()
        if side not in totals:
            missing.append(f"CONTRACT_{index}_SIDE_INVALID"); continue
        quote=contract.get("quote")
        if not isinstance(quote, Mapping):
            missing.append(f"CONTRACT_{index}_QUOTE_MISSING"); continue
        oi=_number(quote,("open_interest","oi"))
        change=_number(quote,("oi_change","change_in_oi","change_oi"))
        if oi is None or oi < 0 or change is None:
            missing.append(f"CONTRACT_{index}_OI_FIELDS_MISSING_OR_INVALID"); continue
        totals[side]["oi"]+=oi; totals[side]["change"]+=change; totals[side]["count"]+=1
    if missing or not totals["CE"]["count"] or not totals["PE"]["count"]:
        return _no_trade("OPTION_CHAIN_OI_INCOMPLETE",missing)
    call_oi,put_oi=totals["CE"]["oi"],totals["PE"]["oi"]
    if call_oi <= 0: return _no_trade("CALL_OPEN_INTEREST_ZERO")
    pcr=put_oi/call_oi
    if not math.isfinite(pcr): return _no_trade("PCR_INVALID")
    call_change,put_change=totals["CE"]["change"],totals["PE"]["change"]
    bullish=pcr>=minimum and put_change>0 and call_change<0
    bearish=pcr<=maximum and call_change>0 and put_change<0
    bias="BULLISH" if bullish else "BEARISH" if bearish else "NEUTRAL"
    aligned=bullish if direction=="LONG_CALL" else bearish
    return {"status":"verified","decision":"OI_SUPPORTS" if aligned else "OI_DOES_NOT_CONFIRM",
        "oi_bias":bias,"intended_direction":direction,"direction_aligned":aligned,
        "pcr":round(pcr,4),"call_open_interest":round(call_oi,2),"put_open_interest":round(put_oi,2),
        "call_oi_change":round(call_change,2),"put_oi_change":round(put_change,2),
        "call_contract_count":totals["CE"]["count"],"put_contract_count":totals["PE"]["count"],
        "blockers":[] if aligned else ["OI_CONTEXT_NOT_ALIGNED_WITH_TRADE_DIRECTION"],"mode":"READ_ONLY"}
