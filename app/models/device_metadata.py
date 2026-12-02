from pydantic import BaseModel, ConfigDict, Field, field_validator


class DeviceMetadataUpdate(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)

    display_name: str | None = Field(default=None, max_length=255)
    category: str | None = Field(default=None, max_length=80)
    site: str | None = Field(default=None, max_length=120)
    location: str | None = Field(default=None, max_length=255)
    floor: str | None = Field(default=None, max_length=40)
    zone: str | None = Field(default=None, max_length=120)
    asset_tag: str | None = Field(default=None, max_length=120)
    notes: str | None = Field(default=None, max_length=4000)

    @field_validator("*")
    @classmethod
    def normalize_empty(cls, value):
        if value is not None and "\x00" in value:
            raise ValueError("Null characters are not allowed")
        return value or None
