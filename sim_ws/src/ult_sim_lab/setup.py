from glob import glob

from setuptools import setup

package_name = "ult_sim_lab"

setup(
    name=package_name,
    version="1.3.0",
    packages=[package_name],
    data_files=[
        ("share/ament_index/resource_index/packages", ["resource/" + package_name]),
        ("share/" + package_name, ["package.xml"]),
        ("share/" + package_name + "/launch", glob("launch/*.launch.py")),
        ("share/" + package_name + "/worlds", glob("worlds/*.sdf")),
    ],
    install_requires=["setuptools"],
    zip_safe=True,
    maintainer="local",
    maintainer_email="local@example.com",
    description="Kinematic simulation lab (simulation only)",
    license="MIT",
    entry_points={
        "console_scripts": [
            "kinematic_sim = ult_sim_lab.kinematic_sim:main",
            "pure_pursuit = ult_sim_lab.pure_pursuit:main",
            "metrics_recorder = ult_sim_lab.metrics_recorder:main",
        ],
    },
)
