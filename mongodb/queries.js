const prague = db.getSiblingDB("prague");
const collection = prague.getCollection("public_spaces");
const coordinates = [14.42076, 50.08804];
const point = {
  type: "Point",
  coordinates: coordinates
};

print("1. Počet všetkých dokumentov");
print("Počet: " + collection.countDocuments());

print("\n2. Počet objektov podľa properties.typ_uap");
collection.aggregate([
  {
    $group: {
      _id: "$properties.typ_uap",
      pocet: { $sum: 1 }
    }
  },
  { $sort: { _id: 1 } }
]).forEach(printjson);

print("\n3. Objekty do 1 000 metrov pomocou $near");
const nearby = collection.find(
  {
    geometry: {
      $near: {
        $geometry: point,
        $maxDistance: 1000
      }
    }
  },
  {
    _id: 1,
    "properties.typ_uap": 1
  }
).toArray();
print("Počet nájdených objektov: " + nearby.length);
nearby.forEach(function (document) {
  printjson({
    _id: document._id,
    typ_uap: document.properties.typ_uap
  });
});

print("\n4. Päť najbližších objektov cez $geoNear");
collection.aggregate([
  {
    $geoNear: {
      near: point,
      key: "geometry",
      distanceField: "distanceMeters",
      spherical: true
    }
  },
  { $limit: 5 },
  {
    $project: {
      _id: 1,
      "properties.typ_uap": 1,
      distanceMeters: 1
    }
  }
]).forEach(printjson);

print("\n5. Vysvetlenie použitia geografického indexu");
const explanation = collection.find({
  geometry: {
    $near: {
      $geometry: point,
      $maxDistance: 1000
    }
  }
}).explain("executionStats");
const winningPlan = explanation.queryPlanner.winningPlan;
printjson({
  stage: winningPlan.stage,
  indexName: winningPlan.indexName,
  keyPattern: winningPlan.keyPattern,
  nReturned: explanation.executionStats.nReturned,
  totalKeysExamined: explanation.executionStats.totalKeysExamined,
  totalDocsExamined: explanation.executionStats.totalDocsExamined
});
