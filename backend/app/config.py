from pydantic_settings import BaseSettings


class Settings(BaseSettings):
    # MongoDB
    mongodb_url: str = "mongodb://127.0.0.1:27017/fitbit_ccp"
    mongodb_db_name: str = "fitbit_ccp"

    # JWT
    jwt_secret_key: str = "changeme-generate-a-random-secret"
    jwt_algorithm: str = "HS256"
    jwt_access_token_expire_minutes: int = 30
    jwt_refresh_token_expire_days: int = 7

    # Fitbit OAuth
    fitbit_client_id: str = "23PGJW"
    fitbit_client_secret: str = ""
    fitbit_redirect_uri: str = "https://localhost:7439/api/fitbit/callback"

    # Server
    server_host: str = "0.0.0.0"
    server_port: int = 7439
    base_url: str = "https://localhost:7439"

    # SSL
    ssl_certfile: str = ""
    ssl_keyfile: str = ""

    # AWS S3 Backup
    aws_access_key_id: str = ""
    aws_secret_access_key: str = ""
    aws_s3_bucket: str = ""
    aws_region: str = "us-east-1"

    # Timezone
    timezone: str = "US/Central"

    # Alert thresholds
    battery_alert_threshold: int = 6
    sync_alert_hours: int = 24

    # Admin emails (comma-separated)
    admin_emails: str = ""

    model_config = {"env_file": ".env", "env_file_encoding": "utf-8"}

    @property
    def fitbit_auth_url(self) -> str:
        scopes = "activity+heartrate+sleep+profile+settings"
        return (
            f"https://www.fitbit.com/oauth2/authorize"
            f"?response_type=code"
            f"&client_id={self.fitbit_client_id}"
            f"&redirect_uri={self.fitbit_redirect_uri}"
            f"&scope={scopes}"
            f"&expires_in=604800"
        )


settings = Settings()
