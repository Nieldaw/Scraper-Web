import os
import asyncio
from apify_client import ApifyClient
from dotenv import load_dotenv

async def main():
    # Ton Token (garde bien les guillemets)
    load_dotenv() # Charge le fichier .env
    APIFY_TOKEN = os.getenv("APIFY_TOKEN")
    
    client = ApifyClient(APIFY_TOKEN)
    
    # L'ID de l'Actor que tu as trouvé sur Apify
    ACTOR_ID = "ninhothedev/swiss-real-estate-scraper" 
    
    run_input = {
        "startUrls": [{"url": "https://www.homegate.ch/acheter/immobilier/canton-de-neuchatel"}],
        "maxItems": 5, 
        "offer": "sale", # Force la recherche sur les ventes
        "locations": ["Neuchâtel"], # Force la localisation
    }

    print("Lancement de l'Actor Apify...")
    run = client.actor(ACTOR_ID).call(run_input=run_input)
    
    print(f"Terminé ! Statut : {run.status}")
    print("Récupération des données :")
    
    for item in client.dataset(run.default_dataset_id).iterate_items():
        print(f"- {item.get('title', 'Sans titre')} | Prix: {item.get('price')}")

if __name__ == "__main__":
    asyncio.run(main())