import os
import json
import uuid
import time
import logging
import requests
from bs4 import BeautifulSoup
import cv2
import numpy as np
import base64
import datetime
import hashlib
from selenium import webdriver
from selenium.webdriver.common.by import By
from selenium.webdriver.support.ui import WebDriverWait
from selenium.webdriver.support import expected_conditions as EC
from selenium.webdriver.chrome.service import Service
from webdriver_manager.chrome import ChromeDriverManager
from selenium.webdriver.chrome.options import Options
from kafka_util import push_to_kafka
from datetime import datetime
from properties import FD_ENDPOINT
from typing import Optional
from typing import Optional, List, Dict, Any
from properties import FAD_EVENT_POSTIVE
from dateutil import parser
from google import scrape_google_images
logging.basicConfig(level=logging.INFO, format='[%(levelname)s] %(message)s')
logger = logging.getLogger(__name__)
def check_blur_image(imagePath,blur_threshold=5):
    image = None

    # Base64 data URL
    if imagePath.startswith("data:image/"):
        try:
            _, encoded = imagePath.split(",", 1)
            encoded += '=' * (-len(encoded) % 4)  # fix padding
            data = base64.b64decode(encoded)
            image = cv2.imdecode(np.frombuffer(data, np.uint8), cv2.IMREAD_COLOR)
        except:
            return True  # treat as blurred if cannot decode

    # URLFD_ENDPOINT
    elif imagePath.startswith("http"):
        try:
            resp = requests.get(imagePath, stream=True, timeout=5)
            if resp.status_code == 200:
                data = np.frombuffer(resp.content, np.uint8)
                image = cv2.imdecode(data, cv2.IMREAD_COLOR)
            else:
                return True
        except:
            return True
    
    elif imagePath.startswith("https"):
        try:
            resp = requests.get(imagePath, stream=True, timeout=5)
            if resp.status_code == 200:
                data = np.frombuffer(resp.content, np.uint8)
                image = cv2.imdecode(data, cv2.IMREAD_COLOR)
            else:
                return True
        except:
            return True

    # Local path
    else:
        image = cv2.imread(imagePath)
        if image is None:
            return True

    # Check if image loaded
    if image is None:
        return True

    gray = cv2.cvtColor(image, cv2.COLOR_BGR2GRAY)
    fm = cv2.Laplacian(gray, cv2.CV_64F).var()
    return fm < blur_threshold

def get_personalityname(org_id, personality_id):
    url = f"https://fakevision.millionvisions.ai/fakeVision/organization/{org_id}/personality/{personality_id}"
    try:
        response = requests.get(url)
        response.raise_for_status()  
        
        data = response.json() 
        return data.get("name", "Name not found")
    
    except requests.exceptions.RequestException as e:
        print(f"Request failed: {e}")
        return None
    except json.JSONDecodeError:
        print("Response is not valid JSON.")
        return None

def construct_list(search_query):
    search_patterns = [
        "cfake {}",
        "{} cfake",
        "xnxx: {}",
        "xvideos: {}",
        "{} zbporn",
        "{} zbporn",
        "{} nude images",
        "xhamster {}",
        "pornhub {}",
        "desifake.com {}",
        "{} desifake.com",
        "{} DeepHot.Link",
        "DeepHot.Link {}",
        "imgfy.net {}",
        
    ]

    # Optional: include variations like only the first word
    query_variations = [
        search_query
        # search_query.split()[0]  # first word
    ]

    # Generate search list dynamically
    serch_list = list({pattern.format(q) for pattern in search_patterns for q in query_variations})
    return serch_list

# ========== BLUR CHECK FUNCTION ==========
# 
def image_check(org_id, personality_id, search_query,batch_size):
    logger.info("----------------------------------------")
    logger.info(search_query)
    logger.info("----------------------------------------")

    serch_list = construct_list(search_query)

    print(f"List search {serch_list}")
    
    for list_name in serch_list:
        print(f" searching {list_name}")
        scraped_json = scrape_google_images(list_name,max_images=batch_size)

    # existing_event_ids = load_existing_event_ids(org_id, personality_id)
    # logger.info(f"evnts:{existing_event_ids}")
        if not scraped_json:
            logger.info("++++++++++++++++++++++++++++++++++++++++++++++no data+++++++++++++++++++++++++++++++++++++++")
        for item in scraped_json:
            logger.info("line 1")
            image_url = item.get("thumbnail_url")
            source_url = item.get("source_url")
            media_source = item.get("media_source")
            published_date = item.get("published_date")
            if not image_url:
                continue
            try:
                # is_blurred = check_blur_image(image_url)
                violation_search_image_url = image_url
                violation_search_page_url = source_url
                published_date=published_date
                media_source = media_source
                safe = True
                # create_time = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
                fad_event = create_fad_event(
                    org_id, personality_id, violation_search_page_url,
                    safe, violation_search_image_url, "IMAGE", media_source, published_date
                )

                update_mongo_db(fad_event)
                time.sleep(5)
                push_to_kafka(FAD_EVENT_POSTIVE,fad_event)
                # insert_event_if_not_exists(fad_event, existing_event_ids)
                logger.info("update Mongo Completed")
            except Exception as e:
                logger.debug(f"Failed to process {image_url}: {e}")
                continue

def create_fad_event(org_id,personality_id, media_url,safe, mediareference_urls, mediatype, media_source, mediacreateTime):
    # event_id = "FAD_{}_{}".format(personality_id,str(int(time.time())))
    event_id = create_fad_event_id(personality_id, media_url)
    # creationTime = get_date_and_time()
    personalityname = get_personalityname(org_id,personality_id)


    fad_event = {
            "eventId": event_id,
            "_id":event_id,
            "orgId": org_id,
            "personalityId":personality_id,
            "personalityName":personalityname,
            "thumbnailUrl":mediareference_urls,
            "mediaUrl":media_url,
            "mediaReferenceUrls": [mediareference_urls],
            "version": 1,
            "safe":safe,
            "mediaType": mediatype,
            "createTime": mediacreateTime,
            "mediaSourceType": media_source,
            "comments": "",
            "eventLog":{},
            "process":{},
            "errorStatus": {},
            "corrections":{}
        }
    logger.info(fad_event)
    
    return fad_event

def create_fad_event_id(personality_id, media_url):
 
    # Generate a hash of the video link to ensure uniqueness
    unique_id = hashlib.md5(media_url.encode()).hexdigest()
 
    event_id = "FAD_{}_{}".format(personality_id,str(unique_id))
 
    return event_id

def update_mongo_db(fd_event):

    MONGO_UPDATE_ENDPOINT = f"{FD_ENDPOINT}/fakevision/organization/event/fad"
    logger.info("-------------------------------------------------------------------")
    if type(fd_event) != dict:
        fd_event = json.loads(fd_event)
    try:
 
        response = requests.post(MONGO_UPDATE_ENDPOINT, json=fd_event)
        logger.info(f"response_code :{response.status_code}")
        logger.info(f"response : {response.json()}")
        
        if response.status_code == 201:
            org_id = fd_event['orgId']
            personality_id = fd_event['personalityId']
            print(f"FD event for Org {org_id} with PersonalityID {personality_id} has been updated to DB ")
        else:
            print("Error in updating FD event to DB")

    except Exception as e:
        print("Exception occured while updating FD event to DB:- ",e)