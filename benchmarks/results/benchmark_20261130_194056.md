# Benchmark — 2026-11-30T19:39:30

- Ollama 0.32.9, model `qwen3:8b`, num_ctx 4096, temperature 0.1, corpus 40 lines
- GPU: NVIDIA GeForce RTX 4060 Laptop GPU (8188 MiB)

## First request

- model loaded before: True · wall 559.6 ms · Ollama load 336.8 ms
- loaded model: 5320 MiB in VRAM of 5320 MiB total, context 4096

## Live translation (warm model, cache miss, end-to-end backend)

| n | min | p50 | p90 | p95 | max | mean | <1 s | <1.5 s | <2 s |
|---|---|---|---|---|---|---|---|---|---|
| 38 | 476.9 | 920.1 | 1096.2 | 1119.4 | 1208.0 | 891.8 | 71.1% | 100.0% | 100.0% |

- generation speed (mean): 46.2 tok/s · retries: 1 · lines with warnings: 0
- prompt: 525 tokens; prompt eval 33.7 ms → 29.3 ms (prefix reuse); generation 13 tokens in 277.1 ms
- GPU during the run: VRAM 6100–6110 MiB, utilisation mean 76.7% / max 97%

## System resources

- idle (other apps running): CPU ort. %100.0 (p95 %100.0), RAM 15541.4 MiB, VRAM 6109.5 MiB (boş min 1688), GPU ort. %2.6, sıcaklık maks 59 °C, güç ort. 18.2 W; ollama runner CPU ort. %0.2, RSS 1067.0 MiB
- during live translation: CPU ort. %99.8 (p95 %100.0), RAM 15676.6 MiB, VRAM 6107.6 MiB (boş min 1688), GPU ort. %77.4, sıcaklık maks 69 °C, güç ort. 58.0 W; ollama runner CPU ort. %58.5, RSS 1067.0 MiB

## Cache

- memory hit p50 1.6 ms · SQLite hit p50 1.6 ms
- repeated corpus lines served from cache during the live run: 2

## Batch (12 lines)

| mode | total ms | per line ms | model calls | errors |
|---|---|---|---|---|
| sequential | 10459.5 | 871.6 | 13 | 0 |
| json | 9873.6 | 822.8 | 2 | 0 |

## Concurrency / priority

- 8 concurrent distinct lines: total 6991.2 ms, per-request p50 4107.7 / max 6981.1 ms
- live line while a 12-line prefetch batch runs: 1494.1 ms
- request right after a cancelled (stale) one: 781.5 ms · cancelled jobs: 1

## Sample translations

- `737.8 ms` Hi everyone, and welcome back to the course.  
  → Merhaba herkese, kursa tekrar hoş geldiniz.
- `813.5 ms` In this lecture, we're going to write our first ROS 2 node  
  → Bu dersimizde ilk ROS 2 node'umuzu yazacağız
- `693.0 ms` using Python and the rclpy library.  
  → Python ve rclpy kütüphanesi kullanarak
- `771.7 ms` So first, let's open a terminal and go to our workspace.  
  → Yani ilk olarak bir terminal açalım ve çalışma alanımıza geçelim.
- `1119.4 ms` cd ~/ros2_ws/src  
  → cd ~/ros2_ws/src
- `1089.2 ms` And now we create a new package with ros2 pkg create my_robot_controller --build-type ament_python.  
  → Şimdi de ros2 pkg create my_robot_controller --build-type ament_python komutu ile yeni bir paket oluşturuyoruz.
- `476.9 ms` Okay.  
  → Tamam.
- `798.1 ms` As you can see, the package has been created with a setup.py file  
  → Gördüğünüz gibi, paket setup.py dosyasıyla oluşturuldu
- `862.3 ms` and a package.xml file that contains the dependencies.  
  → ve bir package.xml dosyası içeriyor ki bu da bağımlılıkları içeriyor.
- `977.8 ms` Now inside the my_robot_controller folder, let's create a file called my_first_node.py.  
  → Şimdi my_robot_controller klasörünüzde, my_first_node.py adlı bir dosya oluşturun.
- `1088.3 ms` We import rclpy and then from rclpy.node we import the Node class.  
  → İlk olarak rclpy'yi import ediyoruz ve ardından rclpy.node'dan Node sınıfını import ediyoruz.
- `789.7 ms` Then we create a class that inherits from Node.  
  → Daha sonra Node sınıfından miras alan bir sınıf oluşturuyoruz.
- `984.1 ms` In the constructor, we call super().__init__ with the name of the node.  
  → Constructor'da, node'ün adını belirterek super().__init__'i çağırırız.
- `900.8 ms` Let's add a timer that calls a callback every second.  
  → Şimdi saniyede bir callback çağrısı yapan bir timer ekleyelim.
- `761.7 ms` So self.create_timer(1.0, self.timer_callback).  
  → Yani self.create_timer(1.0, self.timer_callback).
- `929.0 ms` And in the callback we just log a message with self.get_logger().info().  
  → Ve callback'te sadece self.get_logger().info() ile bir mesaj loglayabiliriz.
- `709.3 ms` Okay, so let's go ahead and run it.  
  → Tamam, şimdi devam edip çalıştıralım.
- `922.3 ms` First, we need to build the workspace with colcon build --symlink-install.  
  → İlk olarak çalışma alanını colcon build --symlink-install ile inşa etmeliyiz.
- `1208.0 ms` Then don't forget to source install/setup.bash, otherwise ROS 2 won't find your package.  
  → Sonra install/setup.bash dosyasını source etmemeyi unutmayın, aksi halde ROS 2 paketinizi bulamaz.
- `675.4 ms` And now ros2 run my_robot_controller test_node.  
  → Şimdi ros2 run my_robot_controller test_node.
- `861.6 ms` As you can see, the node is printing a message every second.  
  → Gördüğünüz gibi, node her saniye bir mesaj yazıyor.
- `898.5 ms` Let's open another terminal and run ros2 node list.  
  → Yeni bir terminal açalım ve ros2 node list komutunu çalıştıralım.
- `688.2 ms` You can see our node here in the list.  
  → Burada node'umuz listede görünüyor.
- `597.9 ms` Now let's talk about topics.  
  → Şimdi topics hakkında konuşalım.
- `1090.5 ms` A topic is a named bus over which nodes exchange messages.  
  → Bir konu, düğümler arasında mesaj alışverişi yapmak için isimlendirilmiş bir demetdir.
- `993.8 ms` One node publishes on the topic, and other nodes can subscribe to it.  
  → Bir node topic'e mesaj yayınlar ve diğer node'lar bu topic'e abone olabilir.
- `920.1 ms` For example, the turtlesim node subscribes to /turtle1/cmd_vel  
  → Örneğin, turtlesim node'ı /turtle1/cmd_vel topic'ine abone olur
- `770.6 ms` which uses the geometry_msgs/msg/Twist message type.  
  → ki geometry_msgs/msg/Twist mesaj türünü kullanır.
- `1150.8 ms` The linear velocity and the angular velocity are both vectors with x, y and z.  
  → Doğrusal hız ve açısal hız hem x, hem y ve hem de z bileşenlerine sahip vektörlerdir.
- `1.7 ms` Okay.  
  → Tamam.
- `925.5 ms` In the next video, we will write a publisher that makes the turtle draw a circle.  
  → Bir sonraki videoda, turtleyi daire çizecek bir publisher yazacağız.
- `1107.7 ms` But before that, let's quickly review the forward kinematics of a two-link arm.  
  → Ama bunun önce, iki uzuvlu kolun ileri kinematiklerini hızlıca gözden geçirelim.
- `1053.9 ms` The end effector position depends on the joint angles theta1 and theta2.  
  → Uç efektör pozisyonu, eklemlerinin açıları theta1 ve theta2'ye bağlıdır.
- `1010.4 ms` And for the inverse kinematics, we solve for the joint angles given the position.  
  → Ve ters kinematik için, pozisyon verildiğinde eklem açılarını çözeriz.
- `1096.2 ms` Near a singularity, the Jacobian loses rank and the solution becomes unstable.  
  → Terkilik yakınında Jacobian (Jacobian) derecesi kaybeder ve çözüm kararlı olmaz.
- `991.6 ms` We'll also tune a PID controller to reduce the overshoot and the steady-state error.  
  → PID kontrolcüyü ayarlayarak aşımı ve kalıcı durum hatasını azaltacağız.
- `1052.4 ms` If the derivative gain is too high, the system becomes sensitive to noise.  
  → Eğer türev kazanç değeri çok yüksekse, sistem gürültüye duyarlı hale gelir.
- `652.4 ms` Alright, that's it for this section.  
  → Tamam, bu bölüm için bu kadar.
- `719.7 ms` I'll see you in the next one.  
  → Bir sonraki bölümde görüşmek üzere.
- `1.3 ms` Okay.  
  → Tamam.
