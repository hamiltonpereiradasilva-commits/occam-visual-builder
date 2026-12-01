"""Declarative OVCL dialog properties.

No Qt imports, runtime execution or filesystem operations.
"""

import re


FILE_PROPERTIES = (
    ("Title", "string", ""),
    ("FileName", "string", ""),
    ("InitialDir", "string", ""),
    ("Filter", "string", "All files (*.*)"),
    ("FilterIndex", "integer", 1),
    ("DefaultExt", "string", ""),
)

DIALOG_SCHEMA = {

    "OpenDialog": FILE_PROPERTIES + (
        ("MultiSelect", "boolean", False),
        ("FileMustExist", "boolean", True),
    ),

    "SaveDialog": FILE_PROPERTIES + (
        ("OverwritePrompt", "boolean", True),
    ),

    "ColorDialog": (
        ("SelectedColor", "color", "#000000"),
        ("FullOpen", "boolean", False),
    ),

    "FontDialog": (
        ("SelectedFont", "string", "Helvetica Neue"),
        ("SelectedSize", "integer", 12),
        ("SelectedColor", "color", "#000000"),
        ("SelectedBold", "boolean", False),
        ("SelectedItalic", "boolean", False),
        ("MinSize", "integer", 6),
        ("MaxSize", "integer", 72),
    ),

    "PrintDialog": (
        ("PrinterName", "string", ""),
        ("Copies", "integer", 1),
        ("FromPage", "integer", 1),
        ("ToPage", "integer", 1),
        ("Collate", "boolean", True),
    ),

    "MessageDialog": (
        ("Title", "string", ""),
        ("Message", "string", ""),
        ("MessageType", "string", "Information"),
        ("Buttons", "string", "OK"),
        ("DefaultButton", "string", "OK"),
    ),
}


COMMON_EVENTS = (
    "OnShow",
    "OnClose",
    "OnAccept",
    "OnCancel",
)

DIALOG_EVENTS = {

    "OpenDialog": COMMON_EVENTS + (
        "OnSelectionChange",
    ),

    "SaveDialog": COMMON_EVENTS,

    "ColorDialog": COMMON_EVENTS + (
        "OnColorChange",
    ),

    "FontDialog": COMMON_EVENTS + (
        "OnFontChange",
    ),

    "PrintDialog": COMMON_EVENTS,

    "MessageDialog": (
        "OnShow",
        "OnClose",
        "OnResult",
    ),
}


MESSAGE_TYPES = {
    "Information",
    "Warning",
    "Error",
    "Confirmation",
}

BUTTON_SETS = {
    "OK": ("OK",),
    "OKCancel": ("OK", "Cancel"),
    "YesNo": ("Yes", "No"),
    "YesNoCancel": ("Yes", "No", "Cancel"),
    "RetryCancel": ("Retry", "Cancel"),
}


def defaults(kind):

    return {
        key: value
        for key, _, value
        in DIALOG_SCHEMA.get(kind, ())
    }


def validate(kind, properties):

    if kind not in DIALOG_SCHEMA:
        return

    values = defaults(kind)
    values.update(properties)

    for key, datatype, _ in DIALOG_SCHEMA[kind]:

        value = values[key]

        if datatype == "boolean":
            if type(value) is not bool:
                raise ValueError(
                    f"{key}: expected boolean"
                )

        elif datatype == "integer":
            if type(value) is not int:
                raise ValueError(
                    f"{key}: expected integer"
                )

        elif datatype == "string":
            if not isinstance(value, str):
                raise ValueError(
                    f"{key}: expected string"
                )

            if len(value) > 65536:
                raise ValueError(
                    f"{key}: string too long"
                )

            if "\x00" in value:
                raise ValueError(
                    f"{key}: invalid null character"
                )

        elif datatype == "color":

            if not isinstance(value, str) or not re.fullmatch(
                r"#[0-9A-Fa-f]{6}", value
            ):
                raise ValueError(
                    f"{key}: expected RGB color"
                )

    if kind in ("OpenDialog", "SaveDialog"):

        count = len(values["Filter"].split(";;"))

        if not 1 <= values["FilterIndex"] <= count:
            raise ValueError("Invalid FilterIndex")

        if not values["Filter"].strip():
            raise ValueError("Empty file filter")

    elif kind == "FontDialog":

        if not values["SelectedFont"].strip():
            raise ValueError("Empty font name")

        if not (
            1 <= values["MinSize"]
            <= values["SelectedSize"]
            <= values["MaxSize"]
            <= 512
        ):
            raise ValueError("Invalid font size range")

    elif kind == "PrintDialog":

        if not 1 <= values["Copies"] <= 999:
            raise ValueError("Invalid copy count")

        if not (
            1 <= values["FromPage"]
            <= values["ToPage"]
            <= 999999
        ):
            raise ValueError("Invalid page range")

    elif kind == "MessageDialog":

        if values["MessageType"] not in MESSAGE_TYPES:
            raise ValueError("Invalid MessageType")

        buttons = BUTTON_SETS.get(values["Buttons"])

        if buttons is None:
            raise ValueError("Invalid Buttons")

        if values["DefaultButton"] not in buttons:
            raise ValueError("Invalid DefaultButton")
