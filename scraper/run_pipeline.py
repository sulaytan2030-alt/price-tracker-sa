from batch_scraper import URLS, run_batch
from upload_to_supabase import upload_results


def main() -> None:
  print("=== Starting Price Tracker Pipeline ===")
  run_batch(URLS, output_file="results.json")
  print("\n=== Uploading Results to Supabase ===")
  upload_results(json_path="results.json")
  print("\n=== Pipeline Completed Successfully ===")


if __name__ == "__main__":
  main()
