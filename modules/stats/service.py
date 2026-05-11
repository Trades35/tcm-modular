# tcm-modular-beta/modules/stats/service.py
"""Stats service - posting pattern analysis (no PySide6)."""

import json
import re
import requests
from datetime import datetime
from collections import Counter
from typing import Dict, List, Optional


class StatsService:
    """Analyzes posting patterns from Tumblr blogs using public API."""
    
    def __init__(self, blog_name: str):
        self.blog_name = blog_name
    
    def analyze_posts(self, num_posts: int = 50) -> Dict:
        """Fetch and analyze post timing data."""
        # Use legacy JSONP endpoint (still works for public blogs)
        url = f"https://{self.blog_name}.tumblr.com/api/read/json?num={num_posts}"
        
        try:
            response = requests.get(
                url, 
                headers={"User-Agent": "TCM-Modular/1.0"}, 
                timeout=15
            )
            
            if response.status_code != 200:
                return {"error": f"HTTP {response.status_code}"}
            
            # Parse JSONP response
            match = re.search(r"var tumblr_api_read = ({.*});", response.text, re.DOTALL)
            if not match:
                return {"error": "Could not parse API response"}
            
            data = json.loads(match.group(1))
            posts = data.get("posts", [])
            
            if not posts:
                return {"error": "No posts found"}
            
            return self._calculate_stats(posts)
            
        except requests.RequestException as e:
            return {"error": f"Connection error: {e}"}
        except Exception as e:
            return {"error": f"Unexpected error: {e}"}
    
    def _calculate_stats(self, posts: List[Dict]) -> Dict:
        """Calculate posting statistics from posts list."""
        # Sort newest first (API returns oldest first typically)
        posts.sort(key=lambda p: int(p.get("unix-timestamp", 0)), reverse=True)
        
        # Calculate gaps between posts
        gaps = []
        timeline = []
        
        for i, post in enumerate(posts):
            ts = int(post.get("unix-timestamp", 0))
            dt = datetime.fromtimestamp(ts)
            post_id = str(post.get("id", ""))
            post_type = post.get("type", "unknown")
            
            gap = None
            if i < len(posts) - 1:
                next_ts = int(posts[i + 1].get("unix-timestamp", 0))
                gap = int((ts - next_ts) / 60)  # Gap in minutes
                gaps.append(gap)
            
            timeline.append({
                "time": dt.strftime("%Y-%m-%d %H:%M"),
                "post_id": post_id,
                "type": post_type,
                "gap": gap,
            })
        
        result = {
            "blog": self.blog_name,
            "total_analyzed": len(posts),
            "timeline": timeline,
            "gaps": gaps,
        }
        
        if gaps:
            avg_gap = sum(gaps) / len(gaps)
            result["avg_gap"] = round(avg_gap, 1)
            result["min_gap"] = min(gaps)
            result["max_gap"] = max(gaps)
            
            # Most common intervals
            gap_counts = Counter(gaps)
            most_common = gap_counts.most_common(3)
            result["most_common"] = [
                {"interval": interval, "count": count}
                for interval, count in most_common
            ]
            
            # Cycle stability (compare recent vs older)
            if len(gaps) >= 20:
                recent_avg = sum(gaps[:10]) / 10
                older_avg = sum(gaps[10:20]) / 10
                result["recent_avg"] = round(recent_avg, 1)
                result["older_avg"] = round(older_avg, 1)
                result["cycle_changed"] = abs(recent_avg - older_avg) > 15
            
            # Prediction for next post
            if posts:
                last_ts = int(posts[0].get("unix-timestamp", 0))
                predicted_gap = most_common[0][0] if most_common else avg_gap
                next_ts = last_ts + int(predicted_gap * 60)
                
                result["last_post_time"] = datetime.fromtimestamp(last_ts).strftime("%Y-%m-%d %H:%M:%S")
                result["predicted_gap"] = predicted_gap
                result["next_post_time"] = datetime.fromtimestamp(next_ts).strftime("%Y-%m-%d %H:%M:%S")
                result["minutes_until_next"] = max(0, int((next_ts - datetime.now().timestamp()) / 60))
        
        return result