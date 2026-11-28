from pydantic_settings import BaseSettings, SettingsConfigDict

class Settings(BaseSettings):
    app_name: str = "Student Affairs Pro"
    secret_key: str
    admin_username: str = "admin"
    admin_password: str
    database_url: str
    access_token_minutes: int = 480
    model_config = SettingsConfigDict(env_file=".env", extra="ignore")

settings = Settings()
