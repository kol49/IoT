"""Durable QoS 1 consumer: acknowledge only after database commit."""
import json
import logging
import os
import time
from pathlib import Path
import paho.mqtt.client as mqtt
from paho.mqtt.properties import Properties
from paho.mqtt.packettypes import PacketTypes
import psycopg
from store import TOPIC, connect, validate, insert

logging.basicConfig(level=logging.INFO, format='%(asctime)s %(message)s')
client = mqtt.Client(mqtt.CallbackAPIVersion.VERSION2, client_id='designspace-storage-v1',
                     protocol=mqtt.MQTTv5, manual_ack=True)
client.username_pw_set('backend', json.loads(Path('/app/clients.json').read_text())['backend'])
client.tls_set(ca_certs='/app/ca.crt')
client.reconnect_delay_set(1, 30)


def on_connect(c, userdata, flags, reason, properties):
    if reason.is_failure:
        logging.error('Broker rejected connection: %s', reason)
        return
    c.subscribe(TOPIC, qos=1)


def on_subscribe(c, userdata, mid, reasons, properties):
    if any(r.is_failure for r in reasons):
        raise RuntimeError('MQTT subscription denied')
    logging.info('READY: subscribed to telemetry')


def on_message(c, userdata, msg):
    try:
        values = validate(msg.topic, msg.payload)
    except (ValueError, KeyError, TypeError, OverflowError):
        logging.warning('Rejected invalid telemetry (payload omitted)')
        c.ack(msg.mid, msg.qos)
        return
    try:
        with connect() as conn:
            inserted = insert(conn, values)
        c.ack(msg.mid, msg.qos)
        logging.info('%s reading %s', 'Stored' if inserted else 'Duplicate', values[0])
    except psycopg.Error:
        # Exit without PUBACK. Docker restarts the consumer and the persistent
        # MQTT session redelivers the unacknowledged QoS 1 message.
        logging.error('Database write failed; restarting without acknowledging MQTT message')
        os._exit(1)


client.on_connect = on_connect
client.on_subscribe = on_subscribe
client.on_message = on_message
props = Properties(PacketTypes.CONNECT)
props.SessionExpiryInterval = 86400
while True:
    try:
        client.connect(os.environ.get('MQTT_HOST', 'broker'), 8883, keepalive=30,
                       clean_start=False, properties=props)
        break
    except OSError:
        logging.warning('Broker unavailable; retrying in five seconds')
        time.sleep(5)
client.loop_forever(retry_first_connection=True)
