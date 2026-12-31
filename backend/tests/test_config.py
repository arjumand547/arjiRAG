from app.config import Settings


def test_supabase_modern_key_variable_names():
    settings = Settings(_env_file=None, SUPABASE_PUBLISHABLE_KEY="sb_publishable_test", SUPABASE_SECRET_KEY="sb_secret_test")
    assert settings.supabase_publishable_key.startswith("sb_publishable_")
    assert settings.supabase_secret_key.startswith("sb_secret_")


def test_legacy_supabase_key_variable_names_remain_accepted():
    settings = Settings(_env_file=None, SUPABASE_ANON_KEY="legacy-public", SUPABASE_SERVICE_ROLE_KEY="legacy-secret")
    assert settings.supabase_publishable_key == "legacy-public"
    assert settings.supabase_secret_key == "legacy-secret"
