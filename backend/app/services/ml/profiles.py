from app.services.ml.configuration import MLConfig, MLResearchProfileConfig


def validate_research_profile(profile_name: str, config: MLConfig) -> MLResearchProfileConfig:
    prof = config.research_profiles.get(profile_name)
    if prof is None:
        raise ValueError(f"Unknown ML research profile: {profile_name}")
    if not prof.enabled or prof.require_live_feed:
        raise ValueError(
            f"ML research profile '{profile_name}' is unavailable while live feeds / FYERS are deferred."
        )
    return prof
