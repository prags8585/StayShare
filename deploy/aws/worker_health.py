"""Process/dependency health only; consumer progress is checked separately through Kafka lag."""
import os
import socket

os.kill(1, 0)
for host, port in (("kafka", 9092), ("mysql", 3306), ("mongo", 27017)):
    with socket.create_connection((host, port), timeout=2):
        pass
