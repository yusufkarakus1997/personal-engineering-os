# sim_ws — izole ROS 2 simülasyon çalışma alanı (Robotik laboratuvarı, V1.3)

- Yalnızca bu projeye aittir; başka hiçbir robot çalışma alanı derlenmez ya da değiştirilmez.
- Paket `ult_sim_lab`: kinematik simülatör (`/cmd_vel` → `/odom`, `/ground_truth`, `/scan`), Pure Pursuit, metrik kaydedici, launch, Gazebo SDF dünyaları.
- Studio → Robotik laboratuvarı → ROS 2 sekmesinden kullanın. Derleme ve çalıştırma yalnızca kullanıcı isteyince olur.
  - Çalıştırma süresi sınırlıdır (≤ 60 s). Ayrı süreç grubu ve `nice 10` kullanılır.
  - ROS_DOMAIN_ID olarak boş bir domain seçilir. Keşif yalnızca localhost (`ROS_AUTOMATIC_DISCOVERY_RANGE=LOCALHOST`).
- Elle denemek için:
  ```bash
  env -i PATH=/usr/bin:/bin HOME=$HOME bash -c 'source /opt/ros/jazzy/setup.bash && cd sim_ws && colcon build --packages-select ult_sim_lab'
  env -i PATH=/usr/bin:/bin HOME=$HOME ROS_DOMAIN_ID=42 ROS_AUTOMATIC_DISCOVERY_RANGE=LOCALHOST bash -c \
    'source /opt/ros/jazzy/setup.bash && source sim_ws/install/setup.bash && ros2 launch ult_sim_lab sim_lab.launch.py duration:=30'
  ```
- `build/`, `install/`, `log/` ve `runs/` git'e eklenmez.
- Yalnızca simülasyon: sonuçlar gerçek bir robotun güvenlik doğrulaması değildir.
