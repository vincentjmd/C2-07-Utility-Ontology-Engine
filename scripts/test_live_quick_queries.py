import asyncio
import httpx

async def main():
    async with httpx.AsyncClient(base_url='http://127.0.0.1:8000') as client:
        roles = [
            'control_room_operator',
            'field_engineer_north',
            'field_engineer_south',
            'customer_service_agent',
            'regulatory_auditor'
        ]
        tokens = {}
        for r in roles:
            resp = await client.post('/api/v1/auth/demo-session', json={'profile_id': r})
            tokens[r] = resp.json()['access_token']
            print(f'Logged in as {r}: token ok')

        queries = {
            'control_room_operator': [
                'Count active outages across the network',
                'What is the current outage status for consumer CONS-VSP-0000002?',
                'Get downstream hierarchy for substation SUB-VSP-001',
                'Show me all electrical assets in Siripuram area',
                'How many transformers are there?',
                'Which localities are covered by the demonstration network?'
            ],
            'field_engineer_north': [
                'Show distribution transformers in Madhurawada',
                'List downstream poles for transformer DTS-VSP-0091',
                'Is there a substation in Madhurawada?',
                'What can a Field Engineer inspect?'
            ],
            'field_engineer_south': [
                'Show distribution transformers in Gajuwaka',
                'Show distribution transformers in Kurmannapalem',
                'List downstream poles for transformer DTS-VSP-0181',
                'What can a Field Engineer inspect?'
            ],
            'customer_service_agent': [
                'What is the current outage status for consumer CONS-VSP-0000001?',
                'What is the current outage status for consumer CONS-VSP-0000002?',
                'Trace upstream network path for consumer CONS-VSP-0000001',
                'What can Customer Service access?',
                'Who are you and what data does this system use?'
            ],
            'regulatory_auditor': [
                'What can an Auditor view?',
                'What is the current outage status for consumer CONS-VSP-0000002?',
                'Trace upstream network path for consumer CONS-VSP-0000001',
                'Who are you and what data does this system use?',
                'Which localities are covered by the demonstration network?'
            ]
        }

        all_ok = True
        for role, q_list in queries.items():
            print(f'\n--- Testing queries for {role} ---')
            tok = tokens[role]
            for q in q_list:
                r = await client.post(
                    '/api/v1/gateway/query',
                    headers={'Authorization': f'Bearer {tok}'},
                    json={'query': q}
                )
                if r.status_code == 200:
                    d = r.json()
                    intent = d.get('resolved_intent')
                    decision = d.get('policy_decision')
                    grounded = d.get('grounded')
                    print(f'  [200 OK] "{q}" -> intent={intent}, policy={decision}, grounded={grounded}')
                else:
                    all_ok = False
                    print(f'  [FAIL {r.status_code}] "{q}": {r.text}')

        if all_ok:
            print('\nALL QUICK QUERIES EXECUTED WITH HTTP 200 OK!')

asyncio.run(main())
