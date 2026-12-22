"""工程骨架的占位测试，阶段 1 起由真实测试替代。"""

import app


def test_app_package_importable() -> None:
    assert app.__name__ == "app"
