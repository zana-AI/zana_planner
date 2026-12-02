import os
import base64
import tempfile
from dotenv import load_dotenv
from llms.llm_model_config import (
    get_fallback_model,
    get_role_models,
    needs_global_location,
    normalize_provider_name,
)


def load_llm_env():
    """
    Loads environment variables from .env and prepares credentials for Vertex AI.
    Also configures LangSmith tracing if LANGCHAIN_API_KEY is present.
    Returns a dict with project, location, model, and LangSmith settings.
    """
    load_dotenv()  # ensure .env is loaded

    openai_key = os.getenv("OPENAI_API_KEY", "")
    deepseek_key = os.getenv("DEEPSEEK_API_KEY", "")
    deepseek_base_url = (os.getenv("DEEPSEEK_BASE_URL", "https://api.deepseek.com/v1") or "").strip() or "https://api.deepseek.com/v1"
    groq_key = os.getenv("GROQ_API_KEY", "")
    groq_base_url = (os.getenv("GROQ_BASE_URL", "https://api.groq.com/openai/v1") or "").strip() or "https://api.groq.com/openai/v1"
    groq_plan_tier = (os.getenv("GROQ_PLAN_TIER", "free") or "").strip().lower() or "free"
    xai_key = os.getenv("XAI_API_KEY", "") or os.getenv("GROK_API_KEY", "")
    xai_base_url = (
        os.getenv("XAI_BASE_URL", "") or os.getenv("GROK_BASE_URL", "") or "https://api.x.ai/v1"
    ).strip() or "https://api.x.ai/v1"
    if groq_plan_tier not in {"free", "developer"}:
        groq_plan_tier = "free"
    env_name = (os.getenv("ENV", "") or os.getenv("ENVIRONMENT", "")).strip().lower()
    llm_provider_requested = (os.getenv("LLM_PROVIDER", "auto") or "auto").strip().lower()

    project_id = os.getenv("GCP_PROJECT_ID")
    location = os.getenv("GCP_LOCATION", "us-central1")
    creds_b64 = os.getenv("GCP_CREDENTIALS_B64")
    fallback_raw = os.getenv("LLM_FALLBACK_ENABLED")
    fallback_provider_raw = os.getenv("LLM_FALLBACK_PROVIDER")
    fallback_gemini_model = get_fallback_model("gemini")
    fallback_openai_model = get_fallback_model("openai")
    fallback_deepseek_model = get_fallback_model("deepseek")
    fallback_groq_model = get_fallback_model("groq")
    fallback_xai_model = get_fallback_model("xai")

    has_gemini_creds = bool(project_id and creds_b64 and location)
    if llm_provider_requested == "auto":
        # Code-owned default provider precedence:
        # Groq first (low latency, no token-quota issues), then xAI, OpenAI, DeepSeek, Gemini.
        if groq_key:
            llm_provider = "groq"
        elif xai_key:
            llm_provider = "xai"
        elif openai_key:
            llm_provider = "openai"
        elif deepseek_key:
            llm_provider = "deepseek"
        elif has_gemini_creds:
            llm_provider = "gemini"
        else:
            raise ValueError(
                "No LLM provider credentials found. Set Groq (GROQ_API_KEY), xAI/Grok (XAI_API_KEY), OpenAI (OPENAI_API_KEY), DeepSeek (DEEPSEEK_API_KEY), or Gemini (GCP_*)."
            )
    elif llm_provider_requested in {"gemini", "google"}:
        llm_provider = "gemini"
        if not has_gemini_creds:
            raise ValueError("LLM_PROVIDER=gemini but Gemini credentials are incomplete.")
    elif llm_provider_requested == "openai":
        llm_provider = "openai"
        if not openai_key:
            raise ValueError("LLM_PROVIDER=openai but OPENAI_API_KEY is missing.")
    elif llm_provider_requested == "deepseek":
        llm_provider = "deepseek"
        if not deepseek_key:
            raise ValueError("LLM_PROVIDER=deepseek but DEEPSEEK_API_KEY is missing.")
    elif llm_provider_requested == "groq":
        llm_provider = "groq"
        if not groq_key:
            raise ValueError("LLM_PROVIDER=groq but GROQ_API_KEY is missing.")
    elif normalize_provider_name(llm_provider_requested) == "xai":
        llm_provider = "xai"
        if not xai_key:
            raise ValueError("LLM_PROVIDER=xai/grok but XAI_API_KEY is missing.")
    else:
        raise ValueError(f"Unsupported LLM_PROVIDER='{llm_provider_requested}'")

    # Provider fallback choice is code-owned by default, with env override support.
    if fallback_provider_raw is not None:
        fallback_provider = normalize_provider_name(fallback_provider_raw.strip().lower() or "openai")
    elif llm_provider == "groq":
        # Keep Groq fallback in-provider by default:
        # openai/gpt-oss-20b -> openai/gpt-oss-120b.
        fallback_provider = "groq"
    elif llm_provider == "gemini":
        # Prefer Groq over DeepSeek/OpenAI when available for lower latency.
        if groq_key:
            fallback_provider = "groq"
        elif xai_key:
            fallback_provider = "xai"
        elif deepseek_key:
            fallback_provider = "deepseek"
        elif openai_key:
            fallback_provider = "openai"
        else:
            fallback_provider = "gemini"
    elif llm_provider == "openai":
        if groq_key:
            fallback_provider = "groq"
        elif xai_key:
            fallback_provider = "xai"
        elif deepseek_key:
            fallback_provider = "deepseek"
        elif has_gemini_creds:
            fallback_provider = "gemini"
        else:
            fallback_provider = "openai"
    elif llm_provider == "deepseek":
        if groq_key:
            fallback_provider = "groq"
        elif xai_key:
            fallback_provider = "xai"
        elif openai_key:
            fallback_provider = "openai"
        elif has_gemini_creds:
            fallback_provider = "gemini"
        else:
            fallback_provider = "deepseek"
    elif llm_provider == "xai":
        if groq_key:
            fallback_provider = "groq"
        elif openai_key:
            fallback_provider = "openai"
        elif deepseek_key:
            fallback_provider = "deepseek"
        elif has_gemini_creds:
            fallback_provider = "gemini"
        else:
            fallback_provider = "xai"
    else:
        fallback_provider = "openai"

    if fallback_raw is None:
        # Code-owned default: on, for every provider and environment.
        # A single-provider outage or rate-limit should degrade to another model,
        # not to an error string in front of a club. This used to read
        # `llm_provider == "groq" or env_name in {...}`, which silently disabled
        # the whole chain in production the moment the primary provider was
        # changed away from Groq.
        fallback_enabled = True
    else:
        fallback_enabled = str(fallback_raw).strip().lower() in ("1", "true", "yes")

    if llm_provider == "gemini":
        tmp = tempfile.NamedTemporaryFile(delete=False, suffix=".json")
        tmp.write(base64.b64decode(creds_b64))
        tmp.close()
        os.environ["GOOGLE_APPLICATION_CREDENTIALS"] = tmp.name

    role_models = get_role_models(llm_provider).as_dict()
    openai_role_models = get_role_models("openai").as_dict()
    gemini_role_models = get_role_models("gemini").as_dict()
    deepseek_role_models = get_role_models("deepseek").as_dict()
    groq_role_models = get_role_models("groq").as_dict()
    xai_role_models = get_role_models("xai").as_dict()

    # Some models (e.g. gemini-3-*) are only available in the "global" region.
    # Allow explicit override via GCP_LLM_LOCATION, otherwise auto-detect.
    if llm_provider == "gemini":
        llm_location = os.getenv("GCP_LLM_LOCATION") or (
            "global"
            if needs_global_location(
                role_models.get("router", ""),
                role_models.get("planner", ""),
                role_models.get("responder", ""),
            )
            else location
        )
    else:
        llm_location = os.getenv("GCP_LLM_LOCATION") or location

    # Configure LangSmith tracing if API key is present
    langsmith_api_key = os.getenv("LANGCHAIN_API_KEY", "")
    langsmith_project = os.getenv("LANGCHAIN_PROJECT", "zana-planner")
    langsmith_enabled = False
    
    if langsmith_api_key:
        os.environ["LANGCHAIN_TRACING_V2"] = "true"
        os.environ["LANGCHAIN_PROJECT"] = langsmith_project
        os.environ["LANGCHAIN_API_KEY"] = langsmith_api_key
        langsmith_enabled = True

    def _float_env(name: str, default: float) -> float:
        try:
            return float(os.getenv(name, str(default)))
        except (TypeError, ValueError):
            return default

    def _int_env(name: str, default: int, minimum: int = 0) -> int:
        try:
            value = int(os.getenv(name, str(default)))
        except (TypeError, ValueError):
            return default
        return max(minimum, value)

    def _bool_env(name: str, default: bool) -> bool:
        raw = os.getenv(name)
        if raw is None:
            return default
        return str(raw).strip().lower() in ("1", "true", "yes", "on")

    gemini_thinking_level = (os.getenv("GEMINI_THINKING_LEVEL", "minimal") or "").strip().lower() or None
    if gemini_thinking_level not in {None, "minimal", "low", "medium", "high"}:
        gemini_thinking_level = "minimal"

    # Keep this code-owned so provider-specific capabilities such as Gemini planner
    # response schemas and Groq rate-limit handling are active by default.
    default_provider_layer_enabled = (
        llm_provider in {"gemini", "openai", "deepseek", "groq", "xai"}
        or env_name in {"staging", "stage", "test", "testing"}
    )
    default_strict_mutation = env_name in {"staging", "stage", "test", "testing"}
    feature_policy = (os.getenv("LLM_FEATURE_POLICY", "safe") or "safe").strip().lower()
    if feature_policy not in {"safe", "balanced", "full"}:
        feature_policy = "safe"

    def _feature_policy_for_role(role: str) -> str:
        role_raw = (os.getenv(f"LLM_FEATURE_POLICY_{role.upper()}", "") or "").strip().lower()
        if role_raw in {"safe", "balanced", "full"}:
            return role_raw
        return feature_policy

    return {
        "LLM_PROVIDER": llm_provider,
        "LLM_PROVIDER_REQUESTED": llm_provider_requested,
        "LLM_PROVIDER_LAYER_ENABLED": _bool_env("LLM_PROVIDER_LAYER_ENABLED", default_provider_layer_enabled),
        "LLM_FEATURE_POLICY": feature_policy,
        "LLM_FEATURE_POLICY_ROUTER": _feature_policy_for_role("router"),
        "LLM_FEATURE_POLICY_PLANNER": _feature_policy_for_role("planner"),
        "LLM_FEATURE_POLICY_RESPONDER": _feature_policy_for_role("responder"),
        "STRICT_MUTATION_EXECUTION": _bool_env("STRICT_MUTATION_EXECUTION", default_strict_mutation),
        "GCP_PROJECT_ID": project_id,
        "GCP_LOCATION": location,
        "GCP_LLM_LOCATION": llm_location,
        # Backward-compatibility key used by some helper modules.
        "GCP_GEMINI_MODEL": gemini_role_models["planner"],
        "LLM_ROUTER_MODEL": role_models["router"],
        "LLM_PLANNER_MODEL": role_models["planner"],
        "LLM_RESPONDER_MODEL": role_models["responder"],
        "LLM_OPENAI_ROUTER_MODEL": openai_role_models["router"],
        "LLM_OPENAI_PLANNER_MODEL": openai_role_models["planner"],
        "LLM_OPENAI_RESPONDER_MODEL": openai_role_models["responder"],
        "OPENAI_API_KEY": openai_key,
        "DEEPSEEK_API_KEY": deepseek_key,
        "DEEPSEEK_BASE_URL": deepseek_base_url,
        "GROQ_API_KEY": groq_key,
        "GROQ_BASE_URL": groq_base_url,
        "GROQ_PLAN_TIER": groq_plan_tier,
        "XAI_API_KEY": xai_key,
        "XAI_BASE_URL": xai_base_url,
        # Backward-compatibility key used by some helper modules.
        "OPENAI_MODEL": openai_role_models["responder"],
        "LLM_DEEPSEEK_ROUTER_MODEL": deepseek_role_models["router"],
        "LLM_DEEPSEEK_PLANNER_MODEL": deepseek_role_models["planner"],
        "LLM_DEEPSEEK_RESPONDER_MODEL": deepseek_role_models["responder"],
        "LLM_GROQ_ROUTER_MODEL": groq_role_models["router"],
        "LLM_GROQ_PLANNER_MODEL": groq_role_models["planner"],
        "LLM_GROQ_RESPONDER_MODEL": groq_role_models["responder"],
        "LLM_XAI_ROUTER_MODEL": xai_role_models["router"],
        "LLM_XAI_PLANNER_MODEL": xai_role_models["planner"],
        "LLM_XAI_RESPONDER_MODEL": xai_role_models["responder"],
        "LLM_FALLBACK_ENABLED": fallback_enabled,
        "LLM_FALLBACK_PROVIDER": fallback_provider,
        "LLM_FALLBACK_GEMINI_MODEL": fallback_gemini_model,
        "LLM_FALLBACK_OPENAI_MODEL": fallback_openai_model,
        "LLM_FALLBACK_DEEPSEEK_MODEL": fallback_deepseek_model,
        "LLM_FALLBACK_GROQ_MODEL": fallback_groq_model,
        "LLM_FALLBACK_XAI_MODEL": fallback_xai_model,
        "LANGSMITH_ENABLED": langsmith_enabled,
        "LANGSMITH_PROJECT": langsmith_project if langsmith_enabled else None,
        # Per-role temperatures: router/planner use low temp for structured output;
        # responder uses higher temp for natural-language variety.
        "LLM_ROUTER_TEMPERATURE": _float_env("LLM_ROUTER_TEMPERATURE", 0.2),
        "LLM_PLANNER_TEMPERATURE": _float_env("LLM_PLANNER_TEMPERATURE", 0.2),
        "LLM_RESPONDER_TEMPERATURE": _float_env("LLM_RESPONDER_TEMPERATURE", 0.7),
        # Gemini reliability/latency controls
        "LLM_REQUEST_TIMEOUT_SECONDS": _float_env("LLM_REQUEST_TIMEOUT_SECONDS", 30.0),
        # For google-genai retries, 1 means "single attempt, no retries".
        "LLM_MAX_RETRIES": _int_env("LLM_MAX_RETRIES", 1, minimum=1),
        "GEMINI_DISABLE_AFC": _bool_env("GEMINI_DISABLE_AFC", True),
        "GEMINI_INCLUDE_THOUGHTS": _bool_env("GEMINI_INCLUDE_THOUGHTS", False),
        "GEMINI_THINKING_LEVEL": gemini_thinking_level,
    }


def model_base_config(cfg: dict, provider: str, model: str) -> dict:
    """Settings shared by short, standalone model calls."""
    temperatures = {
        "router": float(cfg.get("LLM_ROUTER_TEMPERATURE", 0.2)),
        "planner": float(cfg.get("LLM_PLANNER_TEMPERATURE", 0.2)),
        "responder": float(cfg.get("LLM_RESPONDER_TEMPERATURE", 0.7)),
    }
    llm_location = cfg.get("GCP_LLM_LOCATION") or cfg.get("GCP_LOCATION")
    if provider == "gemini" and needs_global_location(model):
        llm_location = "global"
    return {
        "project_id": cfg.get("GCP_PROJECT_ID"),
        "llm_location": llm_location,
        "request_timeout_seconds": min(float(cfg.get("LLM_REQUEST_TIMEOUT_SECONDS", 30.0)), 30.0),
        "max_retries": 1,
        "include_thoughts": False,
        "thinking_level": None,
        "planner_response_schema": None,
        "temperatures": temperatures,
        "feature_policy": "safe",
        "model_name": model,
        "openai_model": model,
        "deepseek_model": model,
        "groq_model": model,
        "xai_model": model,
        "openai_api_key": cfg.get("OPENAI_API_KEY", ""),
        "deepseek_api_key": cfg.get("DEEPSEEK_API_KEY", ""),
        "deepseek_base_url": cfg.get("DEEPSEEK_BASE_URL", "https://api.deepseek.com/v1"),
        "groq_api_key": cfg.get("GROQ_API_KEY", ""),
        "groq_base_url": cfg.get("GROQ_BASE_URL", "https://api.groq.com/openai/v1"),
        "groq_plan_tier": cfg.get("GROQ_PLAN_TIER", "free"),
        "xai_api_key": cfg.get("XAI_API_KEY", "") or cfg.get("GROK_API_KEY", ""),
        "xai_base_url": cfg.get("XAI_BASE_URL", "https://api.x.ai/v1"),
    }
