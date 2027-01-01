"""JCEvns 的错误类型。"""

from __future__ import annotations


class JcevnsError(Exception):
    """可以直接展示给用户的预期错误。

    命令行入口会捕获它，把 message 原样输出到 stderr，
    并返回非零退出码，不打印 Python traceback。
    """

