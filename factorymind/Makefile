.PHONY: setup api web test test-pg e2e lint eval answers validate ingest seed stream gateway sims docker samples graph heatwave live-check image-model

setup:
	cd backend && pip install -r requirements.txt
	cd frontend && npm install
	[ -f .env ] || cp .env.example .env

api:
	cd backend && uvicorn app.main:app --reload --port 8000

web:
	cd frontend && npm run dev

test:            ## backend + gateway tests (SQLite)
	cd backend && pytest -q

test-pg:         ## same tests on PostgreSQL: export DATABASE_URL=postgresql+psycopg://... first
	cd backend && pytest -q

e2e:             ## browser tests (needs: pip install playwright && python -m playwright install chromium)
	cd frontend && npm run build:e2e && python -m pytest e2e -q

lint:
	ruff check backend gateway
	cd frontend && npm run lint && npm run typecheck

eval:            ## retrieval hit-rate / MRR (English + 9-language set)
	cd backend && python -m scripts.evaluate_rag && python -m scripts.evaluate_rag questions_multilingual.jsonl

answers:         ## answer quality: fact recall, citation coverage/support, refusals
	cd backend && python -m scripts.evaluate_answers

validate:        ## real datasets: CWRU bearings + NASA C-MAPSS (downloads ~150 MB once)
	cd backend && python -m scripts.validate_public_datasets

image-model:     ## demo image classifier on synthetic images (retrain on real photos for use)
	cd backend && python -m scripts.train_image_classifier --synthetic --promote

live-check:      ## check configured LLM / STT / DB / Neo4j / notifications
	cd backend && python -m scripts.check_live_setup

ingest:
	cd backend && python -m scripts.ingest --reset

seed:
	cd backend && python -m app.db.seed --reset

stream:
	cd backend && python -m scripts.simulate_stream --asset PUMP-102 --fault bearing_wear --interval 1

sims:            ## MQTT broker+publisher, OPC-UA server, Modbus server (three background processes)
	cd gateway && (python -m simulators.run mqtt --broker & python -m simulators.run opcua & python -m simulators.run modbus & wait)

gateway:         ## needs GATEWAY_API_KEY in the environment (same value as the API's)
	cd gateway && python -m factorymind_gateway --config gateway.example.yaml

docker:
	docker compose up --build

samples:
	cd backend && python -m scripts.make_samples

graph:
	cd backend && python -m scripts.build_graph

heatwave:
	curl -s -X POST localhost:8000/api/models/demo/heat-wave
