"""Chat-with-AI deck edits: ownership, prompt focus, and cleanup of the model's output."""

from app import ai_edit
from tests.test_deck_editor import seed
from tests.test_auth import client, engine, signup  # noqa: F401


def body(**extra):
    return {'instruction': 'Make answers shorter', 'cards': [
        {'ref': 0, 'question': 'What is mitosis?', 'answer': 'A long answer about cell division.', 'tags': ['biology']},
        {'ref': 1, 'question': 'Remove me', 'answer': 'Answer', 'tags': []},
    ], **extra}


def test_ai_edit_returns_cleaned_changes(client, engine, monkeypatch):
    deck_id, _ = seed(client, engine)
    seen = {}

    async def fake(prompt):
        seen['prompt'] = prompt
        return ai_edit.AiEditOut(reply='Shortened 1 answer.', edits=[
            ai_edit.CardChange(ref=0, question='What is mitosis?', answer='Cell division.', tags=['Biology', 'a,b', 'biology']),
            ai_edit.CardChange(ref=99, question='Unknown', answer='ref', tags=[]),
            ai_edit.CardChange(ref=0, question='dup', answer='dup', tags=[]),
        ], deletes=[1, 0, 42], new_cards=[ai_edit.NewCard(question='What is DNA?', answer='Genetic material.', tags=['dna']),
                                          ai_edit.NewCard(question=' ', answer='x', tags=[])])

    monkeypatch.setattr(ai_edit, '_ask', fake)
    response = client.post(f'/api/decks/{deck_id}/ai-edit', json=body(focus=[1]))
    assert response.status_code == 200, response.text
    assert response.json() == {'reply': 'Shortened 1 answer.',
        'edits': [{'ref': 0, 'question': 'What is mitosis?', 'answer': 'Cell division.', 'tags': ['biology', 'a b']}],
        'deletes': [1], 'new_cards': [{'question': 'What is DNA?', 'answer': 'Genetic material.', 'tags': ['dna']}]}
    assert 'Focused refs (the card or cards the student has selected): [1]' in seen['prompt']
    assert '<request>Make answers shorter</request>' in seen['prompt']


def test_ai_edit_requires_owned_deck(client, engine, monkeypatch):
    deck_id, _ = seed(client, engine)
    client.post('/api/auth/logout')
    assert client.post(f'/api/decks/{deck_id}/ai-edit', json=body()).status_code == 401
    signup(client, {'email': 'other@example.com', 'password': 'study-password'})
    assert client.post(f'/api/decks/{deck_id}/ai-edit', json=body()).status_code == 404
