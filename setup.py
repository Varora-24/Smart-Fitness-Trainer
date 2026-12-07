from setuptools import find_packages, setup

setup(
    name="smarttrainer",
    version="1.1.0",
    packages=find_packages(include=["core", "core.*", "app", "app.*"]),
    package_data={
        "core": ["resources/*.task", "resources/*.md"],
        "app": ["assets/icons/*.png", "static/images/*.jpg", "static/css/*.css"],
    },
    python_requires=">=3.11,<3.13",
    description="Computer vision workout and yoga coaching",
)
