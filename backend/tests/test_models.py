import pytest
from datetime import datetime

from app.models.user import UserDocument, FitbitInfo, DeviceInfo
from app.models.daily_summary import DailySummaryDocument
from app.models.intraday import IntradayDocument, INTRADAY_COLLECTIONS
from app.models.sleep import SleepDocument


@pytest.mark.unit
class TestUserDocument:
    def test_minimal_user(self) -> None:
        user = UserDocument(username="test", password="hashed")
        assert user.username == "test"
        assert user.admin is False
        assert user.fitbit_info is None
        assert user.device_id == ""

    def test_full_user(self) -> None:
        user = UserDocument(
            username="full",
            password="hashed",
            email="test@wustl.edu",
            admin=True,
            fitbit_info=FitbitInfo(
                user_id="6YYJTG",
                access_token="abc",
                refresh_token="def",
            ),
            device_id="device0",
            device_info=DeviceInfo(
                id="714162811",
                type="TRACKER",
                deviceVersion="Alta HR",
                battery="Medium",
                batteryLevel=35,
            ),
            trial_start_time=datetime(2024, 1, 1),
            daily_check=True,
        )
        assert user.admin is True
        assert user.fitbit_info is not None
        assert user.fitbit_info.user_id == "6YYJTG"
        assert user.device_info is not None
        assert user.device_info.battery_level == 35

    def test_device_info_alias(self) -> None:
        info = DeviceInfo(batteryLevel=50, deviceVersion="Charge 5", lastSyncTime=None)
        assert info.battery_level == 50
        assert info.device_version == "Charge 5"


@pytest.mark.unit
class TestDataDocuments:
    def test_daily_summary(self) -> None:
        doc = DailySummaryDocument(user_id="6YYJTG", date="2024-01-15", data={"summary": {}})
        assert doc.user_id == "6YYJTG"
        assert doc.date == "2024-01-15"

    def test_intraday(self) -> None:
        doc = IntradayDocument(user_id="6YYJTG", date="2024-01-15", data={"dataset": []})
        assert doc.data == {"dataset": []}

    def test_intraday_collections(self) -> None:
        assert len(INTRADAY_COLLECTIONS) == 6
        assert "intradayStep" in INTRADAY_COLLECTIONS
        assert "intradayHeart" in INTRADAY_COLLECTIONS

    def test_sleep(self) -> None:
        doc = SleepDocument(user_id="6YYJTG", date="2024-01-15", data={"sleep": []})
        assert doc.data == {"sleep": []}
