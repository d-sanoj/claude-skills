"""Models for the test fixture.

BaseModel/BaseSettings are stubs: the classifier detects models by
the base-class name in the AST, exactly as it does for real Pydantic
models, so no Pydantic install is needed to test it.
"""


class BaseModel:
    pass


class BaseSettings:
    pass


class Widget(BaseModel):
    model_config = {"populate_by_name": True}

    label: str = "widget"
    count: int = 0
    dead_field: str = "gone"


class Tokenizer(BaseModel):
    vocab: list

    @property
    def pad_id(self):
        return 0


class Settings(BaseSettings):
    model_config = {}

    live_setting: str = "a"
    dead_setting: str = "b"
    hidden_setting: str = "c"
