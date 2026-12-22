import unittest
from unittest.mock import Mock
import numpy as np
from frontend.local_auth import LocalFaces

class FaceFilterTests(unittest.TestCase):
    def test_small_background_face_is_filtered_before_count(self):
        model=LocalFaces.__new__(LocalFaces)
        model.detector=Mock();model.extractor=Mock()
        model.ids=['person'];model.vectors=np.zeros((1,128));model.vectors[0,0]=1
        vector=np.zeros(128);vector[0]=1
        model.extractor.feature.return_value=vector
        main=[0,0,70,70]+[0]*11;small=[0,0,10,10]+[0]*11
        model.detector.detect.return_value=(None,np.array([main,small]))
        self.assertEqual(model.predict(np.zeros((200,200,3),dtype=np.uint8))[0],'person')
        model.detector.detect.return_value=(None,np.array([main,main]))
        self.assertEqual(model.predict(np.zeros((200,200,3),dtype=np.uint8)),(None,None))
