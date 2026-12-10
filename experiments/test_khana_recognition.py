import unittest
import numpy as np
from khana_recognition import rerank, decision, ranking, standard, unit


class RecognitionTests(unittest.TestCase):
    def test_unsupported_columns_and_reference_group_scores(self):
        rng = np.random.default_rng(9)
        matrix = rng.random((26,61))
        ids = np.array([0,3,5])
        changed = rerank(matrix,ids,np.array([1.,0.,-1.]),1.)
        rest = np.setdiff1d(np.arange(61),ids)
        np.testing.assert_array_equal(changed[:,rest],matrix[:,rest])
        np.testing.assert_array_equal(np.sort(changed[:,ids],axis=1),np.sort(matrix[:,ids],axis=1))
        self.assertEqual(ranking(changed)[0] in ids,ranking(matrix)[0] in ids)

    def test_weak_fallback_and_ties(self):
        matrix=np.array([[.4,.3,.2],[.1,.6,.6]])
        self.assertEqual(ranking(matrix)[0],1)
        np.testing.assert_array_equal(ranking(matrix)[1],[1,2,0])
        self.assertIs(rerank(matrix,None,None,0),matrix)

    def test_uncertainty_and_flat_scores(self):
        np.testing.assert_array_equal(standard(np.ones(9)),np.zeros(9))
        self.assertEqual(decision(.8,.03,[.5,.05]),"confirmation_required")
        self.assertEqual(decision(.8,.05,[.5,.05]),"identified")
        np.testing.assert_allclose(np.linalg.norm(unit([[3.,4.]]),axis=1),[1.])

if __name__=="__main__":
    unittest.main()
