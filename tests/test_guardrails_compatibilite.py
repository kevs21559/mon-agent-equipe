"""Contrat de signature CrewAI sans appel IA ni dépendance CrewAI obligatoire."""
import ast
import inspect
from pathlib import Path
import re
import typing
import unittest


def charger():
    arbre = ast.parse(Path('modules_agence.py').read_text(encoding='utf-8'))
    noms = {'creer_tache_avec_guardrail', 'valider_marche', 'valider_code_complet',
            '_a_fonction_vide_python'}
    nodes = [n for n in arbre.body if isinstance(n, ast.FunctionDef) and n.name in noms]
    env = dict(re=re, ast=ast, _RE_URL=re.compile(r'https?://[^\s]+'),
               _texte_sortie_tache=lambda r: str(r))
    exec(compile(ast.Module(body=nodes, type_ignores=[]), 'modules_agence.py', 'exec'), env)
    return env


class TaskStricte:
    def __init__(self, **kwargs):
        self.kwargs = kwargs
        if 'guardrail' in kwargs:
            sig = inspect.signature(kwargs['guardrail'])
            if len(sig.parameters) != 1:
                raise ValueError('Un seul argument exigé')
            if sig.return_annotation not in (inspect.Signature.empty, typing.Tuple[bool, typing.Any]):
                raise ValueError('If return type is annotated, it must be Tuple[bool, Any]')


class TestGuardrailCompatibilite(unittest.TestCase):
    def setUp(self):
        self.env = charger()
        self.creer = self.env['creer_tache_avec_guardrail']

    def test_reproduction_et_correction_validation_marche(self):
        validateur = self.env['valider_marche']
        with self.assertRaisesRegex(ValueError, 'Tuple'):
            TaskStricte(guardrail=validateur)
        task = self.creer(TaskStricte, validateur, max_retries=2, description='Marché')
        self.assertEqual(task.kwargs['guardrail_max_retries'], 2)
        self.assertEqual(task.kwargs['description'], 'Marché')
        controle = task.kwargs['guardrail']
        self.assertFalse(controle('trop court')[0])
        texte = 'Analyse détaillée. ' * 20 + '\nhttps://example.com\n| Public | Besoin |\n| --- | --- |\n| A | B |'
        self.assertEqual(controle(texte), (True, texte))
        self.assertIs(inspect.signature(controle).return_annotation, inspect.Signature.empty)

    def test_validateur_avec_option_garde_sa_valeur_par_defaut(self):
        appels = []
        def validateur(resultat, minimum=300) -> tuple[bool, str]:
            appels.append((resultat, minimum))
            return len(resultat) >= minimum, resultat
        task = self.creer(TaskStricte, validateur)
        self.assertEqual(task.kwargs['guardrail']('court'), (False, 'court'))
        self.assertEqual(appels, [('court', 300)])

    def test_erreur_validateur_non_masquee(self):
        def validateur(resultat):
            raise RuntimeError('Erreur de contrôle')
        task = self.creer(TaskStricte, validateur)
        with self.assertRaisesRegex(RuntimeError, 'contrôle'):
            task.kwargs['guardrail']('texte')

    def test_ancienne_api_sans_parametre_retries(self):
        class AncienneTask:
            def __init__(self, guardrail, description):
                self.guardrail = guardrail
        task = self.creer(AncienneTask, self.env['valider_marche'], description='Test')
        self.assertFalse(task.guardrail('court')[0])

    def test_sans_guardrail(self):
        task = self.creer(TaskStricte, description='Sans contrôle demandé')
        self.assertNotIn('guardrail', task.kwargs)

    def test_validation_crewai_reelle_si_disponible(self):
        try:
            from crewai import Task
        except ImportError:
            self.skipTest('CrewAI non installé dans cet environnement de test')
        task = self.creer(Task, self.env['valider_marche'],
                          description='Analyse test sans kickoff', expected_output='Tableau sourcé')
        self.assertIsNotNone(task.guardrail)
