"""Assistant de chat : question en français -> requête SQL -> tableau de résultats.

Étape actuelle : réponse SIMULÉE (``mock_answer``), pour valider l'interface. Le branchement à
Claude (schéma de la base dans le prompt système, exécution SELECT seul) remplacera
``answer_question`` sans changer la forme de ``ChatAnswer`` ni de la route ``/api/chat``.
"""

from dataclasses import asdict, dataclass, field

MAX_QUESTION_CHARS = 1000


@dataclass
class ChatAnswer:
    answer: str  # phrase d'introduction, texte brut
    sql: str | None = None  # requête exécutée (affichée à l'utilisateur)
    columns: list[str] = field(default_factory=list)
    rows: list[list[str | int | float | None]] = field(default_factory=list)
    mock: bool = False  # vrai tant que la réponse n'est pas produite par Claude

    def to_dict(self) -> dict:
        return asdict(self)


def mock_answer(question: str) -> ChatAnswer:
    return ChatAnswer(
        answer=(
            "Réponse simulée : Claude n'est pas encore connecté. "
            f"Votre question était : « {question} »."
        ),
        sql=(
            "SELECT city AS commune, COUNT(*) AS biens, ROUND(AVG(price_chf)) AS prix_moyen_chf\n"
            "FROM properties\nWHERE price_chf IS NOT NULL\n"
            "GROUP BY city ORDER BY biens DESC LIMIT 5"
        ),
        columns=["commune", "biens", "prix_moyen_chf"],
        rows=[
            ["Neuchâtel", 42, 785000],
            ["La Chaux-de-Fonds", 31, 512000],
            ["Lausanne", 27, 1120000],
            ["Genève", 19, 1490000],
            ["Sion", 12, 698000],
        ],
        mock=True,
    )


async def answer_question(question: str) -> ChatAnswer:
    return mock_answer(question)
