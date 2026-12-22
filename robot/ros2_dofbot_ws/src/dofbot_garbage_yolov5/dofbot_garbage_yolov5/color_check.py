"""Independent color consistency guard; never relabel a model prediction."""
import cv2
import numpy as np

def observed_color(frame, box):
    x1,y1,x2,y2=map(int,box)
    w,h=x2-x1,y2-y1
    crop=frame[max(0,y1+h//5):min(frame.shape[0],y2-h//5),max(0,x1+w//5):min(frame.shape[1],x2-w//5)]
    if crop.size==0:return None,0.0
    hsv=cv2.cvtColor(crop,cv2.COLOR_BGR2HSV)
    valid=(hsv[:,:,1]>=90)&(hsv[:,:,2]>=55)
    hues=hsv[:,:,0][valid]
    if len(hues)<max(20,crop.shape[0]*crop.shape[1]*.2):return None,0.0
    votes={'Red':int(((hues<=10)|(hues>=170)).sum()),'Yellow':int(((hues>=18)&(hues<=38)).sum()),'Green':int(((hues>=39)&(hues<=89)).sum()),'Blue':int(((hues>=90)&(hues<=135)).sum())}
    name=max(votes,key=votes.get);ratio=votes[name]/len(hues)
    return (name if ratio>=.75 else None),ratio
