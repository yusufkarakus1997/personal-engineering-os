from ...core.registry import ModuleSpec
from .router import router
from .spec import ENTITIES, MIGRATIONS


async def _shutdown(ctx):
    svc = ctx.services.get("robotics") or {}
    lab = svc.get("ros") if isinstance(svc, dict) else None
    if lab is not None:
        await lab.stop()  # never leave a ROS process group behind


MODULE = ModuleSpec(
    name="robotics", title="Robotik laboratuvarı", version="1.3.0", migrations=MIGRATIONS, entities=ENTITIES, router=router,
    shutdown=_shutdown,
    description="Kinematik, planlama, kestirim, kontrol ve RL simülasyonları; senaryo metrikleri; kullanıcı kodlu alıştırmalar; "
                "izole ROS 2 çalışma alanı.")
