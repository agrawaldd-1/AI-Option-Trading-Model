from app.services.ml.schemas import MovementLabel


def classify_movement_label(forward_return: float, neutral_threshold: float) -> MovementLabel:
    if forward_return > neutral_threshold:
        return "UP"
    if forward_return < -neutral_threshold:
        return "DOWN"
    return "SIDEWAYS"
