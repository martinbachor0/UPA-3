const prague = db.getSiblingDB("prague");
const collectionName = "public_spaces";

const validator = {
  $and: [
    {
      $jsonSchema: {
        bsonType: "object",
        required: ["_id", "properties", "geometry"],
        properties: {
          _id: {
            bsonType: "string"
          },
          properties: {
            bsonType: "object",
            required: ["objectid", "id_poskyt", "typ_uap", "globalid"],
            properties: {
              objectid: {
                bsonType: ["int", "long"]
              },
              id_poskyt: {
                bsonType: ["int", "long"]
              },
              typ_uap: {
                bsonType: "string"
              },
              globalid: {
                bsonType: "string"
              }
            }
          },
          geometry: {
            bsonType: "object",
            required: ["type", "coordinates"],
            properties: {
              type: {
                enum: ["Point"]
              },
              coordinates: {
                bsonType: "array",
                minItems: 2,
                maxItems: 2,
                items: {
                  bsonType: ["double", "int", "long", "decimal"]
                }
              }
            }
          }
        }
      }
    },
    {
      $expr: {
        $eq: ["$_id", "$properties.globalid"]
      }
    }
  ]
};

const existing = prague.getCollectionInfos({ name: collectionName });
if (existing.length === 0) {
  prague.createCollection(collectionName, {
    validator: validator,
    validationLevel: "strict",
    validationAction: "error"
  });
} else {
  prague.runCommand({
    collMod: collectionName,
    validator: validator,
    validationLevel: "strict",
    validationAction: "error"
  });
}

const collection = prague.getCollection(collectionName);
collection.createIndex(
  { geometry: "2dsphere" },
  { name: "geometry_2dsphere" }
);
collection.createIndex(
  { "properties.typ_uap": 1 },
  { name: "properties_typ_uap_1" }
);

print("Databáza prague a kolekcia public_spaces sú pripravené.");
print("Validácia dokumentov a požadované indexy sú nastavené.");
