from app.services.risk.configuration import load_risk_config
from app.services.risk.contract_risk import validate_contract_risk
from app.services.risk.schemas import OptionContractQuoteInput


def select_and_validate_contract(
    contract: OptionContractQuoteInput | None,
    strategy_direction: str,
    as_of_timestamp,
):
    risk_cfg, _ = load_risk_config()
    return validate_contract_risk(contract, strategy_direction, risk_cfg, as_of_timestamp=as_of_timestamp)
