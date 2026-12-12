"""在当前 Windows 用户的凭据管理器中保存沟通板专用的通用凭据。"""

import ctypes
from ctypes import wintypes


TARGET = "GloveReadingBoard/DeepSeek"
GENERIC = 1


class Credential(ctypes.Structure):
    _fields_ = [
        ("Flags", wintypes.DWORD), ("Type", wintypes.DWORD), ("TargetName", wintypes.LPWSTR),
        ("Comment", wintypes.LPWSTR), ("LastWritten", wintypes.FILETIME),
        ("CredentialBlobSize", wintypes.DWORD), ("CredentialBlob", ctypes.c_void_p),
        ("Persist", wintypes.DWORD), ("AttributeCount", wintypes.DWORD), ("Attributes", ctypes.c_void_p),
        ("TargetAlias", wintypes.LPWSTR), ("UserName", wintypes.LPWSTR),
    ]


def vault():
    dll = ctypes.WinDLL("advapi32", use_last_error=True)
    dll.CredReadW.argtypes = [wintypes.LPCWSTR, wintypes.DWORD, wintypes.DWORD,
                              ctypes.POINTER(ctypes.POINTER(Credential))]
    dll.CredWriteW.argtypes = [ctypes.POINTER(Credential), wintypes.DWORD]
    dll.CredFree.argtypes = [ctypes.c_void_p]
    dll.CredFree.restype = None
    return dll


def read_key():
    dll = vault()
    ptr = ctypes.POINTER(Credential)()
    if not dll.CredReadW(TARGET, GENERIC, 0, ctypes.byref(ptr)):
        error = ctypes.get_last_error()
        if error == 1168:  # ERROR_NOT_FOUND
            return ""
        raise ctypes.WinError(error)
    try:
        return ctypes.string_at(ptr.contents.CredentialBlob, ptr.contents.CredentialBlobSize).decode("utf-16-le")
    finally:
        dll.CredFree(ptr)


def write_key(key):
    if not 8 <= len(key) <= 256 or not key.isascii() or not key.isprintable() or any(c.isspace() for c in key):
        raise ValueError("密钥格式无效")
    blob = ctypes.create_string_buffer(key.encode("utf-16-le"))
    credential = Credential(Type=GENERIC, TargetName=TARGET, CredentialBlobSize=ctypes.sizeof(blob) - 1,
                            CredentialBlob=ctypes.addressof(blob), Persist=2, UserName="DeepSeek")
    if not vault().CredWriteW(ctypes.byref(credential), 0):
        raise ctypes.WinError(ctypes.get_last_error())
