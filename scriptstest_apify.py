import asyncio
from apify_client import ApifyClient

async def main():
    # Remplace par ton token Apify (disponible dans ton compte Apify)
    APIFY_TOKEN = "ton_token_apify_ici"
    
    # Exemple avec un scraper Homegate existant sur Apify
    client = ApifyClient(APIFY_TOKEN)
    
    run_input = {
        "startUrls": [{"url": "https://www.homegate.ch/acheter/immobilier/canton-de-neuchatel"}],
        "maxItems": 10,
    }

    print("Lancement du scraper Apify...")
    run = client.actor("mon scraper homegate").call(run_input=run_input)
    
    print(f"Scraper terminé. Récupération des données depuis le dataset {run['defaultDatasetId']}...")
    for item in client.dataset(run["defaultDatasetId"]).iterate_items():
        print(item)

if __name__ == "__main__":
    asyncio.run(main())