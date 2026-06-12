from kafka import KafkaProducer
import logging
import json
from properties import KAFKA_SERVER


producer = KafkaProducer(bootstrap_servers=[KAFKA_SERVER])

def push_to_kafka(kafka_topic_name, media_data_json):
    global producer

    # Serialize the dictionary to a JSON string
    media_data_str = json.dumps(media_data_json)
    
    # Convert the JSON string to bytes
    media_data_bytes = media_data_str.encode('utf-8')

    # Send the serialized message to the Kafka topic
    producer.send(kafka_topic_name, media_data_bytes)

    # Flush the producer to ensure all messages are sent
    producer.flush()