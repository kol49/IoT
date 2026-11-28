FROM python:3.12-slim
WORKDIR /app
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt
COPY environment.py designspace_device.py cloud_console.py test_device.py ./
ENTRYPOINT ["python", "-u", "designspace_device.py"]
